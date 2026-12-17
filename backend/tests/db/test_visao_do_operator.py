"""ADR-082 no PostgreSQL: quem não tem "Detalhes técnicos" (o Operator) não recebe máquina, versão,
repositório nem execução de automação que não vê; a fila mostra a ocupação anonimizada. O Manager
continua recebendo tudo."""

from __future__ import annotations

import contextlib
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from modules.dispatch.api.fila import despachar_agora
from tests.db.semente import automacao, instancia_com_sinal, instancia_direta, maquina, publicar

def sem_maquina(texto: str) -> bool:
    """Nenhum nome de máquina nem chave ``maquina...`` (a lista ``maquinas`` vazia fica, para a tela)."""
    return '"maquina' not in texto.replace('"maquinas":[]', "")


ANONIMA = {"posicao", "anonima", "situacao", "inicio_previsto", "termino_previsto"}
TABELA_DO_OPERATOR = {"fila": "gerenciar", "painel": "ver", "historico": "ver", "automacoes": "ver",
                      "agendamentos": "ver", "armazenamento": "ver"}
# Sem "Automações" no papel, a pessoa só vê as automações que recebeu por concessão (a regra de sempre).
TABELA_RESTRITA = {k: v for k, v in TABELA_DO_OPERATOR.items() if k != "automacoes"}


@pytest.fixture(autouse=True)
def _limpa_fila(sessao):
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa'"))
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE status IN ('queued', 'ready', 'running')"
                        " AND enqueue_batch_id IS NOT NULL"))
    sessao.commit()


def _papel(sessao, slug: str, tabela: dict[str, str] | None = None) -> int:
    role = sessao.execute(text("SELECT id FROM roles WHERE slug = :s ORDER BY id LIMIT 1"), {"s": slug}).scalar()
    if role is None:
        role = sessao.execute(text("INSERT INTO roles (name, slug, status, is_system) VALUES (:n, :s, 'active', true) "
                                   "RETURNING id"), {"n": slug.title(), "s": slug}).scalar_one()
    if tabela is not None:
        sessao.execute(text("UPDATE roles SET funcionalidades = CAST(:f AS jsonb) WHERE id = :r"),
                       {"f": json.dumps(tabela), "r": role})
    sessao.commit()
    return role


def _usuario(sessao, role: int) -> int:
    uid = sessao.execute(text("INSERT INTO users (name, email, password_hash, role_id, status, is_active) "
                              "VALUES ('Pessoa', :e, 'x', :r, 'active', true) RETURNING id"),
                         {"e": f"{uuid.uuid4().hex[:10]}@teste.invalid", "r": role}).scalar_one()
    sessao.commit()
    return uid


def _conceder(sessao, automation_id: int, user_id: int, acoes: list[str]) -> None:
    sessao.execute(text("INSERT INTO automation_grants (id, automation_id, user_id, acoes) VALUES (:i, :a, :u, CAST(:c AS jsonb))"),
                   {"i": f"agr_{uuid.uuid4().hex}", "a": automation_id, "u": user_id, "c": json.dumps(acoes)})
    sessao.commit()


@contextlib.contextmanager
def como(cliente, user_id: int, role_id: int, slug: str):
    from modules.access.api.dependencies import get_current_user

    anterior = cliente.app.dependency_overrides[get_current_user]
    cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=user_id, role_id=role_id, role=SimpleNamespace(id=role_id, slug=slug), category_permissions=[], permissions=[])
    try:
        yield
    finally:
        cliente.app.dependency_overrides[get_current_user] = anterior


def _pedir(cliente, version_id: int, chave: str) -> str:
    resposta = cliente.post("/api/v1/fila/execucoes", json={
        "automation_version_id": version_id, "parametros": {"competencia": "11/2026"},
        "itens": [{"chave": chave, "rotulo": f"Empresa {chave}", "grupo": chave, "configuracao": {}}]})
    assert resposta.status_code == 201, resposta.text
    return resposta.json()["jobs"][0]["job_id"]


@pytest.fixture
def cenario(sessao, cliente):
    """A (a pessoa vê) rodando e com mais um na fila; B (não vê) esperando atrás, na mesma máquina."""
    automacao_a, versao_a = automacao(sessao)
    automacao_b, versao_b = automacao(sessao)
    publicar(sessao, versao_a)
    publicar(sessao, versao_b)
    nome_maquina = f"MAQ-SECRETA-{uuid.uuid4().hex[:4]}"
    mch = maquina(sessao, nome_maquina)
    instancia_com_sinal(sessao, instancia_direta(sessao, automacao_a, mch))
    instancia_com_sinal(sessao, instancia_direta(sessao, automacao_b, mch))
    rodando = _pedir(cliente, versao_a, "9801")
    assert [e["job_id"] for e in despachar_agora(sessao)["entregues"]] == [rodando]
    alheio = _pedir(cliente, versao_b, "9802")
    meu = _pedir(cliente, versao_a, "9803")
    nomes = dict(sessao.execute(text("SELECT id, name FROM automations WHERE id IN (:a, :b)"),
                                {"a": automacao_a, "b": automacao_b}).all())
    operador_papel = _papel(sessao, f"operador-{uuid.uuid4().hex[:6]}", TABELA_RESTRITA)
    operador = _usuario(sessao, operador_papel)
    _conceder(sessao, automacao_a, operador, ["ver_execucoes", "ver_telas_e_logs", "executar"])
    return SimpleNamespace(automacao_a=automacao_a, automacao_b=automacao_b, versao_a=versao_a, maquina=nome_maquina,
                           nome_a=nomes[automacao_a], nome_b=nomes[automacao_b], rodando=rodando, alheio=alheio,
                           meu=meu, operador=operador, operador_papel=operador_papel,
                           slug=sessao.execute(text("SELECT slug FROM roles WHERE id = :r"), {"r": operador_papel}).scalar_one())


def test_fila_do_operator_sem_maquinas_e_com_a_ocupacao_anonimizada(cliente, cenario) -> None:
    with como(cliente, cenario.operador, cenario.operador_papel, cenario.slug):
        resposta = cliente.get("/api/v1/fila")
    assert resposta.status_code == 200, resposta.text
    texto, visao = resposta.text, resposta.json()
    assert visao["simples"] is True and visao["maquinas"] == []
    assert cenario.maquina not in texto and cenario.nome_b not in texto
    assert sem_maquina(texto)
    jobs = visao["jobs"]
    anonimos = [j for j in jobs if j.get("anonima")]
    assert len(anonimos) == 1 and set(anonimos[0]) == ANONIMA and anonimos[0]["situacao"] == "aguardando"
    meu = next(j for j in jobs if j.get("job_id") == cenario.meu)
    assert meu["automacao"] == cenario.nome_a and meu["posicao"] > anonimos[0]["posicao"]
    assert all("codigo" not in m for m in meu["motivos"])
    rodando = [r for r in visao["em_execucao"] if not r.get("anonima")]
    assert [r["job_id"] for r in rodando] == [cenario.rodando] and "maquina" not in rodando[0]


def test_manager_continua_vendo_as_maquinas(cliente, sessao, cenario) -> None:
    gestor_papel = _papel(sessao, "manager")
    gestor = _usuario(sessao, gestor_papel)
    _conceder(sessao, cenario.automacao_a, gestor, ["ver_execucoes"])
    with como(cliente, gestor, gestor_papel, "manager"):
        visao = cliente.get("/api/v1/fila").json()
        painel = cliente.get("/api/v1/painel").json()
    assert visao["simples"] is False and any(m["nome"] == cenario.maquina for m in visao["maquinas"])
    meu = next(j for j in visao["jobs"] if j.get("job_id") == cenario.meu)
    assert "maquinas_em_ordem" in meu and "maquina_prevista" in meu
    assert painel["tecnica"] is True and painel["maquinas"]


def test_operator_nao_abre_execucao_que_nao_ve(cliente, sessao, cenario) -> None:
    execucao_b = sessao.execute(text("SELECT execution_id FROM task_executions WHERE id = :j"), {"j": cenario.alheio}).scalar_one()
    with como(cliente, cenario.operador, cenario.operador_papel, cenario.slug):
        acompanhar = cliente.get(f"/api/v1/execucoes/{execucao_b}/acompanhar")
        logs = cliente.get(f"/api/v1/execucoes/{execucao_b}/logs")
        pendencias = cliente.get(f"/api/v1/pendencias/execucoes/{execucao_b}")
    assert acompanhar.status_code in (403, 404) and logs.status_code in (403, 404) and pendencias.status_code in (403, 404)


def test_painel_historico_e_acompanhar_sem_infraestrutura(cliente, sessao, cenario) -> None:
    execucao_a = sessao.execute(text("SELECT execution_id FROM task_executions WHERE id = :j"), {"j": cenario.rodando}).scalar_one()
    sessao.execute(text("UPDATE orchestration_executions SET status = 'failed', completed_at = :a, "
                        "failure_summary = 'Traceback: KeyError na MAQ' WHERE id = (SELECT execution_id FROM task_executions WHERE id = :j)"),
                   {"a": datetime.now(UTC), "j": cenario.meu})
    sessao.commit()
    with como(cliente, cenario.operador, cenario.operador_papel, cenario.slug):
        painel = cliente.get("/api/v1/painel")
        linha = cliente.get("/api/v1/painel/linha-do-tempo")
        recentes = cliente.get("/api/v1/painel/recentes?limite=10")
        historico = cliente.get(f"/api/v1/historico?automacao={cenario.automacao_a}")
        acompanhar = cliente.get(f"/api/v1/execucoes/{execucao_a}/acompanhar")
    assert painel.status_code == 200 and linha.status_code == 403
    for resposta in (painel, recentes, historico, acompanhar):
        assert resposta.status_code == 200, resposta.text
        assert cenario.maquina not in resposta.text and sem_maquina(resposta.text), resposta.url
    assert painel.json()["maquinas"] == [] and painel.json()["tecnica"] is False
    rodando = next(e for e in painel.json()["execucoes"] if e["execucao_id"] == execucao_a)
    assert rodando["competencia"] == "11/2026" and "maquina_id" not in rodando
    falha = next(l for l in historico.json()["execucoes"] if l["status"] == "failed")
    assert falha["falha"] == "A automação não conseguiu terminar." and falha["competencia"] == "11/2026"
    detalhe = acompanhar.json()
    assert detalhe["tecnica"] is False and "versao" not in detalhe["automacao"]
    assert all("despacho" not in j and "pool" not in j for j in detalhe["jobs"])


def test_abas_tecnicas_e_catalogo_fechados_para_o_operator(cliente, sessao, cenario) -> None:
    """O papel Operator do sistema, com a tabela que ele tem hoje no Portal (vê o Catálogo)."""
    a = cenario.automacao_a
    papel = _papel(sessao, "operator", TABELA_DO_OPERATOR)
    pessoa = _usuario(sessao, papel)
    _conceder(sessao, a, pessoa, ["executar"])
    with como(cliente, pessoa, papel, "operator"):
        fechadas = {url: cliente.get(url).status_code for url in (
            f"/api/v1/automations/{a}/versions", f"/api/v1/automations/{a}/sources",
            f"/api/v1/automations/{a}/worker-preferences", f"/api/v1/automations/{a}/requisitos",
            f"/api/v1/automations/{a}/configuracao", f"/api/v1/automations/{a}/dados",
            f"/api/v1/automation-versions/{cenario.versao_a}",
            # O detalhe técnico da execução (tarefas, tentativas, eventos, logs brutos): só com Detalhes técnicos.
            *[f"/api/v1/executions/{uuid.uuid4()}{fim}" for fim in ("", "/tasks", "/attempts", "/events", "/timeline",
                                                                   "/logs", "/metrics", "/progress", "/processes",
                                                                   "/estimativa")],
            "/api/v1/executions")}
        destinos = cliente.get(f"/api/v1/automations/{a}/itens/destinos")
        lista = cliente.get("/api/v1/automations")
        detalhe = cliente.get(f"/api/v1/automations/{a}")
        resumo = cliente.get("/api/v1/automations/catalogo")
        formulario = cliente.get(f"/api/v1/automations/{a}/formulario")
    assert set(fechadas.values()) == {403}, fechadas
    assert lista.status_code == 200 and all(x["key"] is None and x["package_url"] is None for x in lista.json())
    assert detalhe.status_code == 200 and detalhe.json()["key"] is None
    assert resumo.json() == []
    assert formulario.status_code == 200  # os campos do Executar continuam
    assert destinos.status_code == 200 and destinos.json() == []  # o Executar não escolhe máquina


def test_contagem_de_pendencias_artefatos_e_agendamentos(cliente, cenario) -> None:
    with como(cliente, cenario.operador, cenario.operador_papel, cenario.slug):
        contagem = cliente.get("/api/v1/pendencias/contagem")
        artefatos = cliente.get("/api/v1/artefatos")
        agenda = cliente.get("/api/v1/schedules/calendar?from=2026-12-01&to=2026-12-31")
    assert contagem.status_code == 200 and isinstance(contagem.json()["total"], int)
    assert artefatos.status_code == 200, artefatos.text
    corpo = artefatos.json()
    assert {x["id"] for x in corpo["automacoes"]} == {cenario.automacao_a}  # só a que ele vê os arquivos
    assert agenda.status_code == 200, agenda.text
    assert all(i["agent"] is None and i["target_version"] is None for i in agenda.json()["items"])
