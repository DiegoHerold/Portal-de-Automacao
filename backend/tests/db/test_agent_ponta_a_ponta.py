"""Critério de aceite da Fase 1 do Agent novo, de ponta a ponta (``docs/agent/plano.md``, seção 13).

Portal de verdade num subprocesso (uvicorn em HTTPS com a CA de teste, ``--ws-max-size 1048576``, saída
estrita do gateway, banco descartável; ``tests/db/portal_real.py``) e o Agent simulado
(``tools/agent_simulado``) falando só por HTTPS e ``wss`` com a CA fixada. O administrador age por
HTTPS com login real de um usuário cujo papel só tem "Máquinas: gerenciar". A fila e a oferta rodam
como o Celery faz (``despachar_agora``/``ofertar_agora``), neste processo, no mesmo banco: tudo o que
chega ao Agent atravessa o banco até o subprocesso.

1. O Agent se cadastra, fica pendente (sessão sem token, WebSocket recusado), o código errado na
   aprovação dá 422, a aprovação cria a máquina e grava ``agents.machine_id``; o Agent conecta, recebe
   a oferta de um job de 2 itens com parâmetros, baixa o pacote (401/403/200 com o SHA-256), aceita,
   recebe o commit, busca a entrada (igual à do modo direto), renova o lease, inicia, manda eventos e o
   print autenticado (401/403/200, vira imagem do passo com origem agente) e conclui: job e execução
   fechados, travas e reservas liberadas, nada fora do contrato.
2. Revogado ou em quarentena cai na hora (``portal.disconnect`` e 4001 em menos de 3 s), pelo HTTPS do
   próprio Portal e também vindo de outro processo (o aviso atravessa pelo banco, NOTIFY); depois disso
   não há token, o token antigo não conecta nem sobe arquivo e o job não é oferecido.
3. As rotas de Agents recusam quem não tem permissão (a tabela inteira de rotas está em
   ``test_agent_cadastro.py``; aqui, o caminho real por HTTPS).

Rodar só este arquivo (em ``backend/``)::

    .venv\\Scripts\\python.exe -m pytest -q -p no:cacheprovider -W ignore tests/db/test_agent_ponta_a_ponta.py -s
"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import text

from modules.dispatch.api.fila import despachar_agora
from modules.shared.infrastructure.contracts import limits
from tests.db.portal_real import agent, agent_conectado, aprovar, entrar
from tests.db.semente import Agente, Roteiro, execucao, ofertar_agora, tentativa_agente
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_execucao import (  # noqa: F401 - _so_as_maquinas_do_cenario é fixture autouse
    _automacao_com_pacote,
    _item,
    _linha,
    _pedir,
    _so_as_maquinas_do_cenario,
)
from tools.agent_simulado import ConexaoRecusada, SemCommit, nova_instancia

BASE = "/api/v1/agent-gateway"
GERENCIA_MAQUINAS = '{"maquinas": "gerenciar"}'


@pytest.fixture
def gestor(portal_real, sessao):
    """Cliente HTTPS logado de verdade com um papel que só gerencia Máquinas."""
    cliente = entrar(portal_real, sessao, GERENCIA_MAQUINAS)
    yield cliente
    cliente.close()


# --------------------------------------------------------------------------- 1. o ciclo do critério de aceite


def test_agent_simulado_de_ponta_a_ponta(portal_real, gestor, cliente, sessao) -> None:
    from modules.dispatch.domain.entrega import entrada_do_job
    from modules.dispatch.infrastructure.repositories.sqlalchemy_job_tokens import itens_registrados
    from modules.orchestration.infrastructure.orm.models import TaskExecutionRecord
    from tests.db.test_fase4_acompanhar import _passo, jpeg

    inicio = time.monotonic()
    _, version_id, pacote_id, sha256, conteudo = _automacao_com_pacote(sessao)
    ag, outro = agent(portal_real), agent(portal_real)
    try:
        # Cadastro: pendente, sessão sem token e o WebSocket nem abre.
        pedido = ag.cadastrar()
        assert pedido["status"] == "pending" and pedido["verification_code"] == ag.codigo
        pendente = ag.abrir_sessao()
        assert pendente["status"] == "pending" and "token" not in pendente
        with pytest.raises(ConexaoRecusada) as recusa:
            ag.abrir_websocket(token="")
        assert recusa.value.status == 401 and recusa.value.corpo["code"] == "AUTHENTICATION_FAILED"

        # Em Máquinas: o pedido com o código; código errado na aprovação = 422; o certo (digitado em
        # minúsculas e sem hífen) aprova, cria a máquina dedicada e liga o Agent a ela.
        cadastros = gestor.get("/api/v1/agents/cadastros")
        assert cadastros.status_code == 200, cadastros.text
        linha = next(c for c in cadastros.json()["cadastros"] if c["id"] == pedido["enrollment_id"])
        assert linha["codigo_conferencia"] == ag.codigo and linha["status"] == "pendente"
        errado = "AAAAA-AAAAA" if ag.codigo != "AAAAA-AAAAA" else "BBBBB-BBBBB"
        assert aprovar(gestor, ag, codigo_conferencia=errado).status_code == 422
        aprovado = aprovar(gestor, ag, codigo_conferencia=ag.codigo.lower().replace("-", ""))
        assert aprovado.status_code == 200, aprovado.text
        maquina = aprovado.json()["maquina"]
        assert aprovado.json()["maquina_nova"] is True and maquina["tipo"] == "dedicada"
        machine_id = maquina["id"]
        assert _linha(sessao, "SELECT machine_id FROM agents WHERE id = :a", a=ag.agent_id)[0] == machine_id
        sessao_aprovada = ag.aguardar_aprovacao()
        assert sessao_aprovada["machine_id"] == machine_id and sessao_aprovada["identity"] == "strong"

        # O "outro Agent" das recusas 403: aprovado numa máquina que fica fora da fila.
        outro.cadastrar()
        assert aprovar(gestor, outro).status_code == 200
        outro.aguardar_aprovacao()
        sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE id = :m"), {"m": outro.sessao["machine_id"]})
        sessao.commit()

        # Conexão: wss com a CA fixada, handshake, heartbeat com a tela livre e capacidades.
        conectado = ag.conectar()
        assert conectado["payload"]["selected_protocol_version"] == "1.0"
        assert conectado["payload"]["limits"] == limits()["websocket"]
        ag.heartbeat()
        ag.capacidades()

        # Job de 2 itens com parâmetros: a fila entrega ao Agent e a oferta chega pelo WebSocket.
        parametros = {"competencia": "11/2026", "modo": "completo"}
        pedido_job = _pedir(cliente, version_id, [_item("5081", "100"), _item("100", "100", separa=False)], parametros)
        job_id, execution_id = pedido_job["jobs"][0]["job_id"], pedido_job["execution_id"]
        entregues = [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_id]
        assert [(e["modo"], e["executor"], e["maquina_id"]) for e in entregues] == [("agente", ag.agent_id, machine_id)]
        assert any(r.task_execution_id == job_id and r.scheduled for r in ofertar_agora(sessao).results)
        oferta = ag.receber("execution.offer")["payload"]
        tentativa = oferta["execution_attempt_id"]
        assert oferta["task_execution_id"] == job_id and oferta["execution_id"] == execution_id
        assert oferta["input_summary"] == {"itens": 2}
        assert oferta["package"] == {"id": pacote_id, "sha256": sha256, "size_bytes": len(conteudo)}
        assert oferta["execution_mode"] == "interactive"
        assert {"key": f"machine:{machine_id}:screen", "scope": "maquina_tela"} in oferta["resource_locks"]
        assert "parametros" not in oferta and "download_url" not in str(oferta)

        # Antes do commit: o pacote já sai (401 sem sessão, 403 de outro Agent, 200 conferindo o
        # SHA-256); a entrada ainda não (409); e o Agent não inicia.
        url_do_pacote = f"{BASE}/attempts/{tentativa}/package"
        assert ag.http("GET", url_do_pacote).status_code == 401
        assert ag.http("GET", url_do_pacote, token=outro.token).status_code == 403
        assert ag.baixar_pacote(oferta) == conteudo
        assert ag.http("GET", f"{BASE}/attempts/{tentativa}/input", token=ag.token).status_code == 409
        with pytest.raises(SemCommit):
            ag.iniciar({"execution_attempt_id": tentativa, "lease_id": "lea_inventado"})

        # Aceite → commit com lease de 600 s.
        commit = ag.aceitar(oferta, reserved_pools={"interactive": 1})
        assert commit["execution_id"] == execution_id and commit["task_execution_id"] == job_id
        validade = datetime.fromisoformat(commit["lease_expires_at"].replace("Z", "+00:00")) - datetime.now(UTC)
        assert 580 < validade.total_seconds() <= 600

        # Entrada por HTTPS: a mesma montagem do modo direto (parâmetros e itens em ordem de chave).
        entrada = ag.buscar_entrada(commit)
        sessao.expire_all()
        tarefa = sessao.get(TaskExecutionRecord, job_id)
        assert entrada == entrada_do_job(tarefa.parameters, tarefa.input, itens_registrados(sessao, job_id))
        assert entrada == {"parametros": parametros, "itens": [
            {"chave": "100", "rotulo": "Empresa 100", "grupo": "100", "configuracao": {"separar_por_custo": False},
             "atributos": {"codigo": "100", "matriz_codigo": "100"}},
            {"chave": "5081", "rotulo": "Empresa 5081", "grupo": "100", "configuracao": {"separar_por_custo": True},
             "atributos": {"codigo": "5081", "matriz_codigo": "100"}},
        ]}
        assert ag.http("GET", f"{BASE}/attempts/{tentativa}/input").status_code == 401
        assert ag.http("GET", f"{BASE}/attempts/{tentativa}/input", token=outro.token).status_code == 403

        # Lease renovado e início: a execução da fila sai de queued.
        lease = ag.renovar_lease(commit)
        assert lease["status"] == "active" and lease["renewal_sequence"] == 1 and lease["lease_id"] == commit["lease_id"]
        ag.iniciar(commit)
        assert tuple(_linha(sessao, "SELECT e.status, t.status, a.status, a.machine_id, a.executor_id FROM execution_attempts a"
                                    " JOIN task_executions t ON t.id = a.task_execution_id"
                                    " JOIN orchestration_executions e ON e.id = t.execution_id WHERE a.id = :a",
                            a=tentativa)) == ("running", "running", "running", machine_id, ag.agent_id)
        ag.heartbeat()

        # Print do passo: artifact.created → PUT autenticado (401, 403, 200) → artifact.uploaded.
        imagem = jpeg()
        upload = ag.abrir_upload(commit, "passos/img_aceite.jpg", imagem, "image/jpeg")
        assert upload["upload_url"] == f"{BASE}/uploads/{upload['upload_session_id']}"
        assert ag.subir(upload, imagem, "image/jpeg", token="").status_code == 401
        assert ag.subir(upload, imagem, "image/jpeg", token=outro.token).status_code == 403
        subiu = ag.subir(upload, imagem, "image/jpeg")
        assert subiu.status_code == 200, subiu.text
        assert subiu.json()["sha256"] == hashlib.sha256(imagem).hexdigest()
        ag.upload_concluido(commit, upload, imagem)
        assert tuple(_linha(sessao, "SELECT status, origem FROM step_images WHERE imagem_id = 'img_aceite'"
                                    " AND execution_attempt_id = :a", a=tentativa)) == ("pronta", "agente")

        # Eventos da automação (sem alteração): itens, etapa, passo com a imagem e a conclusão.
        r = Roteiro(datetime.now(UTC))
        r.emitir("execucao.iniciada", versao_automacao="2.0.0")
        r.emitir("item.iniciado", item="100", rotulo="Empresa 100", grupo="100", configuracao={"separar_por_custo": False})
        r.etapa("trocar_empresa", 1, item="100")
        _passo(r, rotulo="Abriu a empresa 100", tipo="abriu", imagem_id="img_aceite", item="100")
        r.emitir("item.concluido", item="100", situacao="ok", resumo="TXT gerado")
        r.emitir("item.iniciado", item="5081", rotulo="Empresa 5081", grupo="100", configuracao={"separar_por_custo": True})
        r.emitir("item.concluido", item="5081", situacao="ok", resumo="TXT gerado")
        r.emitir("execucao.concluida", situacao="ok", resumo="2 empresas")
        lote = ag.eventos(commit, r.eventos)
        assert lote["accepted_events"] == len(r.eventos)
        assert lote["acknowledgement"]["highest_contiguous_sequence"] == len(r.eventos)

        # Fim: o job, a execução e a tentativa fecham; a máquina fica livre.
        ag.concluir(commit, "ok", resumo="2 empresas")
        assert tuple(_linha(sessao, "SELECT e.status, t.status, a.status FROM execution_attempts a"
                                    " JOIN task_executions t ON t.id = a.task_execution_id"
                                    " JOIN orchestration_executions e ON e.id = t.execution_id WHERE a.id = :a",
                            a=tentativa)) == ("succeeded", "succeeded", "succeeded")
        assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE execution_attempt_id = :a AND status = 'active'",
                      a=tentativa)[0] == 0
        assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE machine_id = :m AND status = 'active'",
                      m=machine_id)[0] == 0
        assert _linha(sessao, "SELECT count(*) FROM resource_reservations WHERE execution_attempt_id = :a"
                              " AND status IN ('pending', 'active')", a=tentativa)[0] == 0
        assert _linha(sessao, "SELECT status FROM execution_leases WHERE execution_attempt_id = :a", a=tentativa)[0] == "completed"
        assert dict(sessao.execute(text("SELECT item_key, status FROM execution_items WHERE task_execution_id = :t"),
                                   {"t": job_id}).all()) == {"100": "ok", "5081": "ok"}
        visao = cliente.get(f"/api/v1/execucoes/{execution_id}/acompanhar")
        assert visao.status_code == 200 and visao.json()["jobs"][0]["status"] == "succeeded", visao.text

        assert ag.violacoes == [] and outro.violacoes == []
    finally:
        ag.fechar()
        outro.fechar()
    print(f"\naceite de ponta a ponta em {time.monotonic() - inicio:.1f}s: cadastro pendente (sem token, WebSocket 401)"
          f" -> código errado 422 -> aprovado em {machine_id} -> wss -> oferta (2 itens, pacote sem URL) -> pacote"
          " 401/403/200 sha256 -> commit (600 s) -> entrada igual à do direto -> lease -> started -> print 401/403/200"
          " (imagem do passo, origem agente) -> eventos -> completed; travas e reservas liberadas; 0 violações")


# --------------------------------------------------------------------------- 2. revogado cai na hora


@pytest.mark.parametrize("acao,quem,motivo,situacao", [
    ("revogar", "https", "revoked", "revoked"),             # pelo HTTPS do Portal (mesmo processo do WebSocket)
    ("quarentena", "outro_processo", "quarantined", "quarantined"),  # de outro processo: o aviso vem pelo banco
])
def test_agent_revogado_cai_na_hora(portal_real, gestor, cliente, sessao, acao: str, quem: str, motivo: str,
                                    situacao: str) -> None:
    ag = agent_conectado(portal_real, gestor)
    try:
        token_antigo, instancia = ag.token, ag.agent_instance_id
        machine_id = ag.sessao["machine_id"]
        # Uma tentativa rodando deste Agent, com uma sessão de upload aberta por ele.
        _, version_id, *_ = _automacao_com_pacote(sessao)
        _, job = execucao(sessao, version_id, datetime.now(UTC))
        tentativa = tentativa_agente(sessao, job, Agente(ag.agent_id, instancia, machine_id))
        upload = ag.pedir("artifact.created", {"execution_attempt_id": tentativa, "name": "saida/relatorio.txt",
                                               "content_type": "text/plain", "size_bytes": 3})["result"]

        antes = time.monotonic()
        administrador = gestor if quem == "https" else cliente
        resposta = administrador.post(f"/api/v1/agents/{ag.agent_id}/{acao}", json={"motivo": "teste de aceite"})
        assert resposta.status_code == 200, resposta.text
        queda = ag.esperar_queda(timeout=10)
        demorou = queda.momento - antes
        assert queda.codigo == 4001 and queda.desconexao == {"reason": motivo}, queda
        assert demorou < 3.0, demorou

        # Depois: sessão sem token, o token antigo não conecta nem sobe arquivo, e o job não é oferecido.
        depois = ag.abrir_sessao(nova_instancia())
        assert depois["status"] == situacao and "token" not in depois
        with pytest.raises(ConexaoRecusada) as recusa:
            ag.abrir_websocket(token=token_antigo)
        assert recusa.value.status == 401 and recusa.value.corpo["code"] == "AUTHENTICATION_FAILED"
        assert ag.http("PUT", upload["upload_url"], token=token_antigo, content=b"abc").status_code == 401
        assert ag.http("GET", f"{BASE}/attempts/{tentativa}/input", token=token_antigo).status_code == 401

        novo_job = _pedir(cliente, version_id, [_item("7801", "7801")])["jobs"][0]["job_id"]
        assert [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == novo_job] == []
        assert [r for r in ofertar_agora(sessao).results if r.task_execution_id == novo_job] == []
        assert _linha(sessao, "SELECT status FROM task_executions WHERE id = :t", t=novo_job)[0] == "queued"
        assert _linha(sessao, "SELECT count(*) FROM agent_commands WHERE agent_id = :a AND message_type = 'execution.offer'",
                      a=ag.agent_id)[0] == 0
        assert ag.violacoes == []
    finally:
        ag.fechar()
    print(f"\n{acao} ({quem}): portal.disconnect {motivo} + 4001 em {demorou:.2f}s; depois sessão '{situacao}' sem token,"
          " token antigo 401 no WebSocket, no upload e na entrada; job novo não é oferecido")


# --------------------------------------------------------------------------- 3. permissão das rotas de Agents


def test_rotas_de_agents_recusam_quem_nao_tem_permissao_pelo_https(portal_real, cliente, sessao) -> None:
    ag = agent(portal_real)
    sem_permissao = entrar(portal_real, sessao, '{"historico": "ver"}')
    anonimo = httpx.Client(base_url=portal_real.url, verify=ag.portal.tls, timeout=15)
    try:
        pedido = ag.cadastrar()
        pedido_id = pedido["enrollment_id"]
        rotas = [
            ("GET", "/api/v1/agents/cadastros", None),
            ("POST", f"/api/v1/agents/cadastros/{pedido_id}/aprovar",
             {"codigo_conferencia": ag.codigo, "nova_maquina": {"nome": ag.nome_maquina}, "tipo": "dedicada"}),
            ("POST", f"/api/v1/agents/cadastros/{pedido_id}/recusar", {"motivo": "não sou eu"}),
            ("POST", f"/api/v1/agents/{ag.agent_id}/quarentena", {}),
            ("POST", f"/api/v1/agents/{ag.agent_id}/revogar", {}),
            ("POST", f"/api/v1/agents/{ag.agent_id}/reaprovar", None),
            ("GET", "/api/v1/agents", None),
            ("GET", f"/api/v1/agents/{ag.agent_id}", None),
            ("POST", f"/api/v1/agents/{ag.agent_id}/disable", {}),
            ("POST", f"/api/v1/agents/{ag.agent_id}/diagnostics", {}),
        ]
        for metodo, caminho, corpo in rotas:
            r = sem_permissao.request(metodo, caminho, json=corpo)
            assert r.status_code == 403, (metodo, caminho, r.status_code, r.text)
            assert anonimo.request(metodo, caminho, json=corpo).status_code == 401, (metodo, caminho)
        # Nada mudou: o pedido continua pendente e a máquina ainda não tem sessão.
        assert _linha(sessao, "SELECT status FROM agent_enrollment_requests WHERE id = :i", i=pedido_id)[0] == "pendente"
        assert ag.abrir_sessao()["status"] == "pending"
        assert ag.violacoes == []
    finally:
        cliente.post(f"/api/v1/agents/cadastros/{pedido['enrollment_id']}/recusar", json={"motivo": "limpeza do teste"})
        sem_permissao.close()
        anonimo.close()
        ag.fechar()
    print(f"\nrotas de Agents pelo HTTPS: {len(rotas)} rotas -> 403 para o papel sem 'Máquinas: gerenciar' e 401 sem login;"
          " o pedido segue pendente")
