"""Máquinas da automação em ordem e prioridade padrão (Técnico › Como roda, 17/12/2026; ADR-079), com a fila e o
despacho de verdade."""

from __future__ import annotations

import json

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


def _agent_novo(sessao, version_id: int, m: dict[str, str]) -> tuple[str, str]:
    """Os dois Agents na 0.5.2 (só aceitam a versão que terminou a implantação). Devolve (chave, versão) publicadas."""
    for nome in ("A", "B"):
        sessao.execute(text("UPDATE agents SET current_version = '0.5.2' WHERE id = :a"), {"a": m[f"agente_{nome}"]})
        sessao.execute(text("INSERT INTO estados_desejados (machine_id, revisao, documento, emitido_em)"
                            " VALUES (:m, 1, CAST(:d AS jsonb), now())"),
                       {"m": m[nome], "d": json.dumps({"recursos": ["inventario", "implantacao"]})})
    sessao.commit()
    return tuple(sessao.execute(text("SELECT chave, versao FROM catalogo_publicacoes WHERE automation_version_id = :v"),
                                {"v": version_id}).one())


def _implantacao(sessao, machine_id: str, chave: str, versao: str, situacao: str) -> None:
    sessao.execute(text(
        "INSERT INTO implantacoes_de_maquina (machine_id, chave, versao, revisao, situacao, relatorio, atualizada_em, recebido_em)"
        " VALUES (:m, :c, :v, 1, :s, '{}', now(), now())"
        " ON CONFLICT (machine_id, chave, versao) DO UPDATE SET situacao = :s"),
        {"m": machine_id, "c": chave, "v": versao, "s": situacao})
    sessao.commit()


def test_maquina_sem_a_versao_pronta_nao_recebe_o_job(sessao, cliente) -> None:
    """21/12/2026: a A não tinha a versão, recusava, e o job voltava sempre para ela; a B, com tudo pronto, nunca o via."""
    _, version_id, m = _cenario(sessao)
    chave, versao = _agent_novo(sessao, version_id, m)
    _implantacao(sessao, m["A"], chave, versao, "aguardando_configuracao")
    _implantacao(sessao, m["B"], chave, versao, "disponivel")
    job = _pedir(cliente, version_id, "7201")
    assert _entrega(sessao, job)["maquina_id"] == m["B"]


def test_sem_nenhuma_maquina_pronta_o_job_espera_com_o_motivo_e_sai_quando_ela_fica_pronta(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    chave, versao = _agent_novo(sessao, version_id, m)
    _gravar(cliente, automation_id, [m["A"], m["B"]])
    job = _pedir(cliente, version_id, "7202")
    assert _entrega(sessao, job) is None
    linha = next(j for j in cliente.get("/api/v1/fila").json()["jobs"] if j["job_id"] == job)
    assert "versao_nao_pronta" in [x["codigo"] for x in linha["motivos"]] and linha["maquina_prevista"] is None
    visao = cliente.get(f"/api/v1/automations/{automation_id}/maquinas-do-despacho").json()
    assert {x["situacao"] for x in visao["maquinas"]} == {"indisponivel"}

    _implantacao(sessao, m["B"], chave, versao, "disponivel")
    assert _entrega(sessao, job)["maquina_id"] == m["B"]
    rastro = _requisitos(sessao, job)["rastro_do_despacho"]
    assert (rastro["preferencial"], rastro["motivo"]) == (m["A"], "preferencial_sem_a_versao")


def test_andamento_ok_tambem_conta_como_pronta(sessao, cliente) -> None:
    _, version_id, m = _cenario(sessao)
    chave, versao = _agent_novo(sessao, version_id, m)
    andamento = {"items": [{"kind": "automation", "key": chave, "version": versao, "state": "ok"}]}
    sessao.execute(text("UPDATE estados_desejados SET andamento = CAST(:a AS jsonb) WHERE machine_id = :m"),
                   {"m": m["B"], "a": json.dumps(andamento)})
    sessao.commit()
    assert _entrega(sessao, _pedir(cliente, version_id, "7203"))["maquina_id"] == m["B"]


def test_agent_que_nao_exige_a_implantacao_recebe_como_antes(sessao, cliente) -> None:
    """Sem estado desejado com o recurso, ou Agent antigo: a oferta vai e o Agent decide."""
    _, version_id, m = _cenario(sessao)
    _agent_novo(sessao, version_id, m)
    sessao.execute(text("UPDATE estados_desejados SET documento = '{}' WHERE machine_id = :m"), {"m": m["A"]})
    sessao.commit()
    assert _entrega(sessao, _pedir(cliente, version_id, "7205"))["maquina_id"] == m["A"]


def test_oferta_recusada_nao_aparece_como_concluida_na_linha_do_tempo(sessao, cliente) -> None:
    _, version_id, m = _cenario(sessao)
    job = _pedir(cliente, version_id, "7204")
    for numero, situacao in ((1, "rejected"), (2, "expired"), (3, "failed")):
        sessao.execute(text(
            "INSERT INTO execution_attempts (id, task_execution_id, attempt_number, status, agent_id, agent_instance_id,"
            " executor_type, executor_id, machine_id, completed_at) SELECT :i, :t, :n, :s, agent_id, id, 'agent', agent_id, :m, now()"
            " FROM agent_instances WHERE agent_id = :a"),
            {"i": f"att_{version_id}_{numero}", "t": job, "n": numero, "s": situacao, "a": m["agente_A"], "m": m["A"]})
    sessao.commit()
    linha = cliente.get("/api/v1/painel/linha-do-tempo").json()
    feitos = [b for x in linha["maquinas"] if x["maquina_id"] == m["A"] for b in x["blocos"] if b["tipo"] == "feito"]
    assert [b["situacao"] for b in feitos] == ["failed"]


def test_memoria_da_versao_de_tela(sessao, cliente) -> None:
    from modules.dispatch.infrastructure.repositories import SqlAlchemyAutomationVersionReader

    _, version_id, _ = _cenario(sessao)
    leitor = SqlAlchemyAutomationVersionReader(sessao)
    bruto = json.loads(sessao.execute(text("SELECT raw_content FROM automation_manifests WHERE automation_version_id = :v"),
                                      {"v": version_id}).scalar_one())
    for declarada, esperado in ((None, (16_384, 512)), (3072, (16_384, 3072))):
        bruto.pop("resources", None)
        if declarada:
            bruto["resources"] = {"memory_mb": declarada}
        sessao.execute(text("UPDATE automation_manifests SET raw_content = :r WHERE automation_version_id = :v"),
                       {"r": json.dumps(bruto), "v": version_id})
        sessao.commit()
        sessao.expire_all()
        versao = leitor.get_published_snapshot(version_id)
        assert versao.execution_mode == "interactive"
        assert (versao.resources["memory_mb"], versao.resources["memory_free_mb"]) == esperado


def test_a_fila_diz_por_que_a_maquina_escolhida_nao_recebeu(sessao, cliente) -> None:
    """21/12/2026: a linha do tempo dizia que o DET começava agora e ele nunca saía da fila, sem motivo na tela."""
    from modules.dispatch.application.use_cases import ScheduleTaskExecution
    from modules.dispatch.infrastructure.adapters import build_dispatch_adapters

    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["A"]])
    sessao.execute(text(
        "INSERT INTO agent_resource_snapshots (id, agent_id, agent_instance_id, memory_available_mb, observed_at, expires_at,"
        " revision) SELECT 'snap_' || a.id, a.id, i.id, 100, now(), now() + interval '5 minutes', 1 FROM agents a"
        " JOIN agent_instances i ON i.agent_id = a.id WHERE a.id = :a"), {"a": m["agente_A"]})
    sessao.commit()
    job = _pedir(cliente, version_id, "7206")
    assert _entrega(sessao, job)["maquina_id"] == m["A"]
    d = build_dispatch_adapters(sessao)
    resultado = ScheduleTaskExecution(d.ready_tasks, d.attempts, d.offers, d.automation_versions, d.candidates, d.decisions,
                                      d.reservations, d.locks, d.commands, d.outbox, d.transaction).execute(job)
    assert resultado.scheduled is False
    linha = next(j for j in cliente.get("/api/v1/fila").json()["jobs"] if j["job_id"] == job)
    motivo = next(x["texto"] for x in linha["motivos"] if x["codigo"] == "entrega_nao_passou")
    assert motivo.startswith(f"A-{version_id}: ") and "tem 100 MB de memória livre e a automação pede" in motivo
    assert linha["inicio_previsto"] is None


# ---------------------------------------------------------------- prazo na fila com máquina livre (ADR-085)

def _ja_esperou(sessao, job: str, segundos: int) -> None:
    sessao.execute(text(
        "UPDATE task_executions SET requirements_snapshot = requirements_snapshot || jsonb_build_object("
        "'espera_com_maquina_livre', jsonb_build_object('acumulado_s', CAST(:s AS int), 'em', NULL)) WHERE id = :t"),
        {"t": job, "s": segundos})
    sessao.commit()


def _recusado(sessao, job: str, maquina_id: str) -> None:
    """O job voltou para a fila porque a máquina escolhida não passou na conferência, e espera para tentar de novo."""
    falha = {"code": "NO_ELIGIBLE_AGENT", "machine_id": maquina_id, "reasons": [
        {"code": "INSUFFICIENT_MEMORY", "details": {"available_mb": 1800, "required_mb": 3072}}]}
    sessao.execute(text("UPDATE task_executions SET available_at = now() + interval '5 minutes',"
                        " last_scheduling_failure = CAST(:f AS jsonb) WHERE id = :t"), {"t": job, "f": json.dumps(falha)})
    sessao.commit()


def _tarefa(sessao, job: str):
    return sessao.execute(text("SELECT t.status, t.failure_summary, e.status AS execucao, e.id AS execution_id,"
                               " e.failure_summary AS resumo FROM task_executions t JOIN orchestration_executions e"
                               " ON e.id = t.execution_id WHERE t.id = :t"), {"t": job}).one()


def test_job_sai_da_fila_depois_do_prazo_com_maquina_livre(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["A"]])
    job = _pedir(cliente, version_id, "8501")
    _recusado(sessao, job, m["A"])

    assert job not in despachar_agora(sessao)["encerrados"]
    assert _requisitos(sessao, job)["espera_com_maquina_livre"]["em"]
    _ja_esperou(sessao, job, 720)
    linha = next(j for j in cliente.get("/api/v1/fila").json()["jobs"] if j["job_id"] == job)
    assert "há 12 min com máquina livre sem começar: sai da fila ao completar 15 min" in [x["texto"] for x in linha["motivos"]]

    _ja_esperou(sessao, job, 900)
    assert job in despachar_agora(sessao)["encerrados"]
    t = _tarefa(sessao, job)
    assert (t.status, t.execucao) == ("cancelled", "cancelled")
    assert t.resumo == "Não começou a tempo: ficou 15 min na fila com máquina livre."
    assert f"A-{version_id}: tem 1800 MB de memória livre e a automação pede 3072 MB" in t.failure_summary
    assert cliente.get(f"/api/v1/fila/execucoes/{t.execution_id}/continuar").json()["pode"] is True


def test_prazo_nao_conta_com_a_maquina_do_job_sem_sinal(sessao, cliente) -> None:
    """A outra máquina está livre, mas não é da lista da automação."""
    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["A"], {"id": m["B"], "habilitada": False}])
    sessao.execute(text("UPDATE agents SET connectivity_status = 'offline' WHERE id = :a"), {"a": m["agente_A"]})
    sessao.commit()
    job = _pedir(cliente, version_id, "8502")
    _ja_esperou(sessao, job, 5000)
    assert job not in despachar_agora(sessao)["encerrados"]
    assert _tarefa(sessao, job).status == "queued"


def test_prazo_zero_nao_tira_ninguem_da_fila(sessao, cliente, monkeypatch) -> None:
    import modules.dispatch.infrastructure.adapters.fila as adaptador

    original = adaptador.ler_limite
    monkeypatch.setattr(adaptador, "ler_limite", lambda db, chave: 0 if chave == "queue.max_idle_seconds" else original(db, chave))
    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["A"]])
    job = _pedir(cliente, version_id, "8503")
    _recusado(sessao, job, m["A"])
    _ja_esperou(sessao, job, 5000)
    assert job not in despachar_agora(sessao)["encerrados"]
    assert _tarefa(sessao, job).status == "queued"


def test_job_que_pode_ser_entregue_vai_mesmo_com_o_prazo_passado(sessao, cliente) -> None:
    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["A"]])
    job = _pedir(cliente, version_id, "8504")
    _ja_esperou(sessao, job, 5000)
    assert _entrega(sessao, job)["maquina_id"] == m["A"]


def test_aviso_e_texto_de_quem_nao_comecou_a_tempo() -> None:
    from datetime import UTC, datetime

    from modules.telemetry.application.visao_simples import falha_para_pessoa
    from modules.telemetry.domain.notificacoes import FALHA, fim_de_execucao

    resumo = "Não começou a tempo: ficou 15 min na fila com máquina livre."
    aviso = fim_de_execucao("exe_1", "cancelled", 1, "DET", datetime.now(UTC), resumo)
    # ADR-095: um aviso só, de falha (nunca falha e término juntos); cancelada por uma pessoa não avisa.
    assert aviso is not None and aviso.evento == FALHA and aviso.titulo == "DET" and "fila" in aviso.texto
    assert fim_de_execucao("exe_1", "cancelled", 1, "DET", datetime.now(UTC)) is None
    texto = falha_para_pessoa("cancelled", resumo)
    assert "fila" in texto["o_que_aconteceu"] and "Continuar" in texto["o_que_fazer"]
    assert falha_para_pessoa("cancelled", None)["o_que_aconteceu"] == "A execução foi cancelada."
