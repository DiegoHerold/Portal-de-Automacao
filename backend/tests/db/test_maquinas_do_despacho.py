"""Máquinas da automação em ordem e prioridade padrão (Técnico › Como roda, 17/12/2026; ADR-079), com a fila e o
despacho de verdade."""

from __future__ import annotations

from sqlalchemy import text

import pytest

from modules.dispatch.api.fila import despachar_agora
from tests.db.semente import agente, automacao, maquina, publicar


@pytest.fixture(autouse=True)
def _so_as_maquinas_do_cenario(sessao):
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa'"))
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE status IN ('queued', 'ready')"
                        " AND enqueue_batch_id IS NOT NULL"))
    sessao.commit()


def _cenario(sessao) -> tuple[int, int, dict[str, str]]:
    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    maquinas = {}
    for nome in ("A", "B"):
        mch = maquina(sessao, f"{nome}-{version_id}")
        maquinas[nome] = mch
        maquinas[f"agente_{nome}"] = agente(sessao, mch).agent_id
    return automation_id, version_id, maquinas


def _pedir(cliente, version_id: int, chave: str, **extra) -> str:
    corpo = {"automation_version_id": version_id, "parametros": {"competencia": "10/2026"},
             "itens": [{"chave": chave, "rotulo": f"Empresa {chave}", "grupo": chave,
                        "configuracao": {"separar_por_custo": True}}], **extra}
    resposta = cliente.post("/api/v1/fila/execucoes", json=corpo)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()["jobs"][0]["job_id"]


def _gravar(cliente, automation_id: int, maquinas: list, modo: str = "proxima") -> dict:
    corpo = {"modo": modo, "maquinas": [m if isinstance(m, dict) else {"id": m, "habilitada": True} for m in maquinas]}
    resposta = cliente.put(f"/api/v1/automations/{automation_id}/maquinas-do-despacho", json=corpo)
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _entrega(sessao, job: str) -> dict | None:
    return next((e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job), None)


def _requisitos(sessao, job: str) -> dict:
    return sessao.execute(text("SELECT requirements_snapshot FROM task_executions WHERE id = :t"), {"t": job}).scalar_one()


def test_vai_para_a_preferencial_da_automacao_e_guarda_o_rastro(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    visao = _gravar(cliente, automation_id, [m["B"], m["A"]])
    assert [x["id"] for x in visao["maquinas"]] == [m["B"], m["A"]]
    assert [x["papel"] for x in visao["maquinas"]] == ["preferencial", "alternativa"]
    assert visao["maquinas"][0]["situacao"] == "disponivel"

    job = _pedir(cliente, version_id, "9801")
    entrega = _entrega(sessao, job)
    assert entrega is not None and entrega["executor"] == m["agente_B"]
    rastro = _requisitos(sessao, job)["rastro_do_despacho"]
    assert rastro["preferencial"] == m["B"] and rastro["usada"] == m["B"] and rastro["motivo"] is None
    assert rastro["usada_nome"].startswith("B-") and rastro["ordem"] == [m["B"], m["A"]]
    assert rastro["prioridade_pedida"] == 0 and rastro["espera_s"] is not None
    execucao = sessao.execute(text("SELECT execution_id FROM task_executions WHERE id = :t"), {"t": job}).scalar_one()
    acompanhar = cliente.get(f"/api/v1/execucoes/{execucao}/acompanhar")
    assert acompanhar.status_code == 200, acompanhar.text
    despacho = next(j for j in acompanhar.json()["jobs"] if j["job_id"] == job)["despacho"]
    assert despacho["preferencial"].startswith("B-") and despacho["alternativa"] is False
    assert despacho["prioridade_aplicada"] == "Normal"


def test_preferencial_sem_sinal_vai_para_a_alternativa_com_o_motivo(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["B"], m["A"]])
    sessao.execute(text("UPDATE agents SET connectivity_status = 'offline' WHERE id = :a"), {"a": m["agente_B"]})
    sessao.commit()
    assert _gravar(cliente, automation_id, [m["B"], m["A"]])["maquinas"][0]["situacao"] == "offline"

    job = _pedir(cliente, version_id, "9802")
    entrega = _entrega(sessao, job)
    assert entrega is not None and entrega["executor"] == m["agente_A"]
    rastro = _requisitos(sessao, job)["rastro_do_despacho"]
    assert rastro["motivo"] == "preferencial_sem_sinal" and "sem sinal" in rastro["motivo_texto"]


def test_modo_aguardar_deixa_o_job_na_fila_ate_a_preferencial_voltar(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["B"], m["A"]], modo="aguardar")
    sessao.execute(text("UPDATE agents SET connectivity_status = 'offline' WHERE id = :a"), {"a": m["agente_B"]})
    sessao.commit()

    job = _pedir(cliente, version_id, "9803")
    assert _entrega(sessao, job) is None
    linha = next(j for j in cliente.get("/api/v1/fila").json()["jobs"] if j["job_id"] == job)
    assert any("sem sinal" in motivo["texto"] for motivo in linha["motivos"])

    sessao.execute(text("UPDATE agents SET connectivity_status = 'online' WHERE id = :a"), {"a": m["agente_B"]})
    sessao.commit()
    entrega = _entrega(sessao, job)
    assert entrega is not None and entrega["executor"] == m["agente_B"]


def test_desabilitada_e_pulada_e_todas_desabilitadas_seguram_o_job(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    visao = _gravar(cliente, automation_id, [{"id": m["B"], "habilitada": False}, m["A"]])
    assert [x["papel"] for x in visao["maquinas"]] == ["desabilitada", "preferencial"]
    job = _pedir(cliente, version_id, "9804")
    assert _entrega(sessao, job)["executor"] == m["agente_A"]

    _gravar(cliente, automation_id, [{"id": m["B"], "habilitada": False}, {"id": m["A"], "habilitada": False}])
    outro = _pedir(cliente, version_id, "9805")
    assert _entrega(sessao, outro) is None
    linha = next(j for j in cliente.get("/api/v1/fila").json()["jobs"] if j["job_id"] == outro)
    assert any(motivo["codigo"] == "nenhuma_maquina_habilitada" for motivo in linha["motivos"])


def test_ordem_do_pedido_vale_sobre_a_da_automacao(sessao, cliente) -> None:
    from datetime import UTC, datetime

    from modules.dispatch.infrastructure.adapters.fila import build_fila

    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["B"], m["A"]])
    fila = build_fila(sessao)
    resultado = fila.enfileirar.execute(
        automation_version_id=version_id, parametros={"competencia": "10/2026"}, prioridade=None,
        itens=[{"chave": "9806", "rotulo": "Empresa 9806", "grupo": "9806", "configuracao": {"separar_por_custo": True}}],
        solicitante="1", now=datetime.now(UTC), maquinas=[m["A"], m["B"], m["A"]])
    fila.transaction.commit()
    job = resultado["jobs"][0]["job_id"]
    assert _requisitos(sessao, job)["maquinas_em_ordem"] == [m["A"], m["B"]]
    assert _entrega(sessao, job)["executor"] == m["agente_A"]


def test_maquina_que_recebeu_a_automacao_depois_entra_no_fim_e_remover_tira_da_maquina(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["B"]])
    sessao.execute(text("INSERT INTO preparos_de_automacao (machine_id, automation_version_id) VALUES (:m, :v)"),
                   {"m": m["A"], "v": version_id})
    sessao.commit()
    visao = cliente.get(f"/api/v1/automations/{automation_id}/maquinas-do-despacho").json()
    assert [(x["id"], x["salva"], x["tem_a_automacao"]) for x in visao["maquinas"]] == [
        (m["B"], True, False), (m["A"], False, True)]

    resposta = cliente.delete(f"/api/v1/automations/{automation_id}/maquinas-do-despacho/{m['A']}")
    assert resposta.status_code == 200, resposta.text
    assert [x["id"] for x in resposta.json()["maquinas"]] == [m["B"]]
    assert sessao.execute(text("SELECT count(*) FROM preparos_de_automacao WHERE machine_id = :m"),
                          {"m": m["A"]}).scalar_one() == 0
    acao = sessao.execute(text("SELECT action FROM audit_events WHERE resource_id = :a ORDER BY occurred_at DESC LIMIT 1"),
                          {"a": str(automation_id)}).scalar_one()
    assert acao == "automacao.maquina_removida"


def test_remover_espera_execucao_desta_automacao_rodando_na_maquina(sessao, cliente) -> None:
    from tests.db.semente import Agente, tentativa_agente

    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["A"]])
    job = _pedir(cliente, version_id, "9807")
    instancia = sessao.execute(text("SELECT id FROM agent_instances WHERE agent_id = :a"), {"a": m["agente_A"]}).scalar_one()
    tentativa_agente(sessao, job, Agente(m["agente_A"], instancia, m["A"]))
    resposta = cliente.delete(f"/api/v1/automations/{automation_id}/maquinas-do-despacho/{m['A']}")
    assert resposta.status_code == 409 and "rodando" in resposta.text


def test_gravar_recusa_lista_invalida(sessao, cliente) -> None:
    automation_id, _, m = _cenario(sessao)
    url = f"/api/v1/automations/{automation_id}/maquinas-do-despacho"
    assert cliente.put(url, json={"modo": "outro", "maquinas": []}).status_code == 422
    assert cliente.put(url, json={"maquinas": [{"id": m["A"]}, {"id": m["A"]}]}).status_code == 422
    assert cliente.put(url, json={"maquinas": [{"id": "mch_nao_existe"}]}).status_code == 422


def test_prioridade_padrao_vale_para_o_pedido_sem_prioridade(sessao, cliente) -> None:
    automation_id, version_id, _ = _cenario(sessao)
    resposta = cliente.patch(f"/api/v1/automations/{automation_id}/prioridade-padrao", json={"prioridade": "high"})
    assert resposta.status_code == 200, resposta.text
    assert cliente.patch(f"/api/v1/automations/{automation_id}/prioridade-padrao",
                         json={"prioridade": "urgente"}).status_code == 422
    job = _pedir(cliente, version_id, "9808")
    assert sessao.execute(text("SELECT priority FROM task_executions WHERE id = :t"), {"t": job}).scalar_one() == 50
    pedido = _pedir(cliente, version_id, "9809", prioridade=-10)
    assert sessao.execute(text("SELECT priority FROM task_executions WHERE id = :t"), {"t": pedido}).scalar_one() == -10
