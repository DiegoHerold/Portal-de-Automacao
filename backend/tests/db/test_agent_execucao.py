"""Caminho de execução do modo agente (Fase 1, Pacote D), no PostgreSQL de teste.

O ciclo inteiro passa pelo WebSocket em processo: pedido na fila → despacho → oferta conforme o contrato
(``input_summary`` e o pacote sem URL) → aceite → commit (lease de 600 s) → entrada por HTTPS igual à do
modo direto → pacote com SHA-256 → renovação do lease → ``execution.started`` (a execução da fila sai de
``queued``) → eventos → print autenticado vira imagem do passo → fim com ``result.situacao`` → job e
execução fechados, travas, reservas e lease liberados. Tudo o que o Portal manda é conferido contra
``contracts/`` (``violacoes`` vazio).

Os outros cenários usam o roteador do gateway direto (sem WebSocket): fim de cada job pela situação
declarada (execução com mais de um job), recusa que devolve o job à fila com espera, e as rotas HTTPS
da tentativa e do upload com as recusas (401, 403, 409, 422).
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from modules.shared.infrastructure.contracts import AGENT_TO_PORTAL, validate_document, validate_message
from tests.db.semente import Agente, Roteiro, automacao, ofertar_agora, publicar
from tests.db.test_agent_cadastro import (  # noqa: F401 - _limite_de_agents_folgado é fixture autouse
    BASE,
    _limite_de_agents_folgado,
    abrir_sessao,
    aprovar,
    pedir_cadastro,
)
from tests.db.test_agent_gateway import _heartbeat, conectado, gateway  # noqa: F401 - gateway é fixture

SESSAO_DE_TELA = {"available": True, "locked": False, "session_type": "console"}


def _agora_texto(delta: timedelta = timedelta()) -> str:
    return (datetime.now(UTC) + delta).isoformat().replace("+00:00", "Z")


@pytest.fixture(autouse=True)
def _so_as_maquinas_do_cenario(sessao):
    """Cada cenário começa sem as máquinas e os jobs esperando de testes anteriores (o banco é da sessão)."""
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa'"))
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE status IN ('queued', 'ready')"))
    sessao.commit()


def _automacao_com_pacote(sessao) -> tuple[int, int, str, str, bytes]:
    """Versão publicada com um pacote ZIP de verdade no armazenamento local e o manifesto assinado pela
    cadeia de teste (com cada arquivo do ZIP). Devolve (automation_id, version_id, package_id, sha256, conteúdo)."""
    from tests.db.confianca_de_teste import assinar_versao

    from infrastructure.storage import get_package_storage

    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as zip_:
        zip_.writestr("automacao/__main__.py", f"print('versão {version_id}')\n")
    conteudo = memoria.getvalue()
    pacote, bucket, chave = sessao.execute(text(
        "SELECT p.id, s.bucket, s.object_key FROM automation_packages p JOIN stored_objects s ON s.id = p.stored_object_id"
        " WHERE p.automation_version_id = :v"), {"v": version_id}).one()
    caminho = get_package_storage().open_local_path(bucket, chave)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    sha256 = hashlib.sha256(conteudo).hexdigest()
    sessao.execute(text("UPDATE automation_packages SET sha256 = :h, size_bytes = :n WHERE id = :p"),
                   {"h": sha256, "n": len(conteudo), "p": pacote})
    sessao.commit()
    assinar_versao(sessao, version_id, conteudo)
    return automation_id, version_id, pacote, sha256, conteudo


def _pedir(cliente, version_id: int, itens: list[dict[str, Any]], parametros: dict[str, Any] | None = None) -> dict:
    resposta = cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": version_id, "itens": itens,
                                                           "parametros": parametros or {"competencia": "11/2026"},
                                                           "prioridade": 0})
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def _item(chave: str, grupo: str, separa: bool = True) -> dict[str, Any]:
    return {"chave": chave, "rotulo": f"Empresa {chave}", "grupo": grupo, "configuracao": {"separar_por_custo": separa},
            "atributos": {"codigo": chave, "matriz_codigo": grupo}}


def _linha(sessao, sql: str, **params: Any) -> Any:
    sessao.expire_all()
    return sessao.execute(text(sql), params).one()


def _cabecalho(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------- Agent pelo roteador (sem WebSocket)


def _envelope(ag: Agente, tipo: str, payload: dict[str, Any]) -> dict[str, Any]:
    envelope = {"protocol_version": "1.0", "message_id": f"msg_{uuid.uuid4().hex}", "message_type": tipo,
                "sent_at": _agora_texto(), "agent_id": ag.agent_id, "agent_instance_id": ag.instance_id, "payload": payload}
    erro = validate_message(envelope, AGENT_TO_PORTAL)
    assert erro is None, f"{tipo}: {erro.code} {erro.path} {erro.message}"
    return envelope


def _rotear(sessao, ag: Agente, tipo: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    from gateway.agent_gateway.message_router import route_agent_message

    return route_agent_message(sessao, _envelope(ag, tipo, payload)).result


def _agent_com_sessao(cliente, sessao, *, recebe_jobs: bool = True) -> tuple[Agente, str]:
    """Agent cadastrado e aprovado de verdade (máquina dedicada nova), com sessão e a instância como a
    conexão deixaria: online, protocolo 1.0 e um heartbeat com a sessão de tela livre. ``recebe_jobs``
    False: a máquina dele sai da fila (o "outro Agent" dos testes de recusa não disputa o job)."""
    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    token = abrir_sessao(cliente, m, instancia).json()["token"]
    sessao.execute(text("INSERT INTO agent_instances (id, agent_id, process_started_at, connected_at, negotiated_protocol_version)"
                        " VALUES (:i, :a, now(), now(), '1.0')"), {"i": instancia, "a": m.agent_id})
    sessao.execute(text("UPDATE agents SET connectivity_status = 'online', protocol_version = '1.0' WHERE id = :a"),
                   {"a": m.agent_id})
    sessao.commit()
    machine_id = _linha(sessao, "SELECT machine_id FROM agents WHERE id = :a", a=m.agent_id)[0]
    ag = Agente(m.agent_id, instancia, machine_id)
    _rotear(sessao, ag, "agent.heartbeat", _heartbeat(interactive_session=SESSAO_DE_TELA))
    if not recebe_jobs:
        sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE id = :m"), {"m": machine_id})
        sessao.commit()
    return ag, token


def _oferecer(sessao, *jobs: str) -> dict[str, Any]:
    """Despacho da fila e oferta (o que o Celery faz) de um dos ``jobs`` (a fila escolhe qual vai
    primeiro); devolve o payload da oferta criada."""
    from modules.dispatch.api.fila import despachar_agora

    entregues = [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] in jobs]
    assert len(entregues) == 1 and entregues[0]["modo"] == "agente", entregues
    resultado = [r for r in ofertar_agora(sessao).results if r.task_execution_id == entregues[0]["job_id"]]
    assert resultado and resultado[0].scheduled, resultado
    return dict(_linha(sessao, "SELECT payload FROM agent_commands WHERE id = :c", c=resultado[0].command_id)[0])


def _aceitar(sessao, ag: Agente, oferta: dict[str, Any]) -> dict[str, Any]:
    _rotear(sessao, ag, "execution.accepted", {"execution_offer_id": oferta["execution_offer_id"],
                                               "execution_attempt_id": oferta["execution_attempt_id"],
                                               "accepted_at": _agora_texto()})
    sessao.expire_all()
    return dict(sessao.execute(text("SELECT payload FROM agent_commands WHERE agent_id = :a AND message_type = 'execution.commit'"
                                    " AND payload->>'execution_attempt_id' = :t"),
                               {"a": ag.agent_id, "t": oferta["execution_attempt_id"]}).scalar_one())


def _comecar(sessao, ag: Agente, oferta: dict[str, Any]) -> None:
    _rotear(sessao, ag, "execution.started", {"execution_offer_id": oferta["execution_offer_id"],
                                              "execution_attempt_id": oferta["execution_attempt_id"],
                                              "started_at": _agora_texto()})


def _terminar(sessao, ag: Agente, tentativa: str, tipo: str = "execution.completed", **payload: Any) -> None:
    _rotear(sessao, ag, tipo, {"execution_attempt_id": tentativa, "event_id": f"evt_{uuid.uuid4().hex}",
                               "event_sequence": 1, "occurred_at": _agora_texto(), **payload})


# --------------------------------------------------------------------------- o ciclo inteiro pelo WebSocket


def _esperar(a, tipo: str, segundos: float = 15.0) -> dict[str, Any]:
    """A próxima mensagem do Portal do tipo pedido (as outras ficam guardadas)."""
    fim = datetime.now(UTC) + timedelta(seconds=segundos)
    while datetime.now(UTC) < fim:
        corpo = a.mensagem(segundos)
        if corpo["message_type"] == tipo:
            return corpo
        a.guardados.append(corpo)
    raise AssertionError(f"{tipo} não chegou")


def _confirmar_comando(a, comando: dict[str, Any]) -> None:
    ack = a.enviar("agent.command.ack", {"command_id": comando["command"]["command_id"],
                                         "command_sequence": comando["command"]["command_sequence"], "status": "received"})
    assert a.resposta(ack)["message_type"] == "portal.ack"


def _enviar(a, tipo: str, payload: dict[str, Any]) -> dict[str, Any]:
    resposta = a.resposta(a.enviar(tipo, payload))
    assert resposta["message_type"] == "portal.ack", resposta
    return resposta["payload"]


def test_ciclo_do_modo_agente_pelo_websocket(cliente, gateway, sessao) -> None:
    from tests.db.test_fase4_acompanhar import _passo, jpeg

    _, version_id, pacote_id, sha256, conteudo = _automacao_com_pacote(sessao)
    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    outro = pedir_cadastro(cliente)
    aprovar(cliente, outro)
    token_do_outro = abrir_sessao(cliente, outro).json()["token"]
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE id = (SELECT machine_id FROM agents WHERE id = :a)"),
                   {"a": outro.agent_id})  # o outro Agent só serve para as recusas: não disputa o job
    sessao.commit()
    instancia = f"agi_{uuid.uuid4().hex[:20]}"

    with conectado(cliente, m, instancia) as a:
        token = abrir_sessao(cliente, m, instancia).json()["token"]  # outra sessão da mesma instância (HTTPS)
        machine_id = _linha(sessao, "SELECT machine_id FROM agents WHERE id = :a", a=m.agent_id)[0]
        _enviar(a, "agent.heartbeat", _heartbeat(interactive_session=SESSAO_DE_TELA))

        pedido = _pedir(cliente, version_id, [_item("5081", "100"), _item("100", "100", separa=False)])
        job_id = pedido["jobs"][0]["job_id"]
        execution_id = pedido["execution_id"]
        assert _linha(sessao, "SELECT status, origin FROM orchestration_executions WHERE id = :e", e=execution_id)[0] == "queued"
        from modules.dispatch.api.fila import despachar_agora

        assert [e["modo"] for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_id] == ["agente"]
        assert any(r.task_execution_id == job_id and r.scheduled for r in ofertar_agora(sessao).results)

        # Oferta: formato do contrato, entrada só como resumo, pacote sem URL, trava de tela da máquina.
        oferta = _esperar(a, "execution.offer")
        corpo = oferta["payload"]
        assert corpo["input_summary"] == {"itens": 2}
        assert corpo["package"] == {"id": pacote_id, "sha256": sha256, "size_bytes": len(conteudo)}
        assert corpo["execution_mode"] == "interactive" and corpo["execution_id"] == execution_id
        assert corpo["automation"]["version_id"] == str(version_id) and corpo["automation"]["key"] == "dominio.integracao_contabil"
        assert {"key": f"machine:{machine_id}:screen", "scope": "maquina_tela"} in corpo["resource_locks"]
        assert corpo["timeouts"]["lease_duration_seconds"] == 600
        assert "download_url" not in json.dumps(oferta) and "parametros" not in json.dumps(oferta)
        _confirmar_comando(a, oferta)
        tentativa = corpo["execution_attempt_id"]

        # Antes do commit: a entrada ainda não sai (409); o pacote já pode ser baixado.
        assert cliente.get(f"{BASE}/attempts/{tentativa}/input", headers=_cabecalho(token)).status_code == 409

        _enviar(a, "execution.accepted", {"execution_offer_id": corpo["execution_offer_id"], "execution_attempt_id": tentativa,
                                          "accepted_at": _agora_texto(), "reserved_pools": {"interactive": 1}})
        commit = _esperar(a, "execution.commit")
        assert commit["payload"]["execution_attempt_id"] == tentativa and commit["payload"]["execution_id"] == execution_id
        validade = datetime.fromisoformat(commit["payload"]["lease_expires_at"].replace("Z", "+00:00")) - datetime.now(UTC)
        assert 590 < validade.total_seconds() <= 600
        _confirmar_comando(a, commit)

        # Entrada por HTTPS: a mesma do modo direto (itens em ordem de chave, com o retrato do pedido).
        assert cliente.get(f"{BASE}/attempts/{tentativa}/input").status_code == 401
        assert cliente.get(f"{BASE}/attempts/{tentativa}/input", headers=_cabecalho(token_do_outro)).status_code == 403
        entrada = cliente.get(f"{BASE}/attempts/{tentativa}/input", headers=_cabecalho(token))
        assert entrada.status_code == 200, entrada.text
        assert validate_document("enrollment/v1/attempt-input.schema.json", entrada.json()) is None
        assert entrada.json() == {"parametros": {"competencia": "11/2026"}, "itens": [
            {"chave": "100", "rotulo": "Empresa 100", "grupo": "100", "configuracao": {"separar_por_custo": False},
             "atributos": {"codigo": "100", "matriz_codigo": "100"}},
            {"chave": "5081", "rotulo": "Empresa 5081", "grupo": "100", "configuracao": {"separar_por_custo": True},
             "atributos": {"codigo": "5081", "matriz_codigo": "100"}},
        ]}

        # Pacote: só com a sessão desta instância; o conteúdo confere com o SHA-256 da oferta.
        assert cliente.get(f"{BASE}/attempts/{tentativa}/package").status_code == 401
        assert cliente.get(f"{BASE}/attempts/{tentativa}/package", headers=_cabecalho(token_do_outro)).status_code == 403
        baixado = cliente.get(f"{BASE}/attempts/{tentativa}/package", headers=_cabecalho(token))
        assert baixado.status_code == 200 and hashlib.sha256(baixado.content).hexdigest() == corpo["package"]["sha256"]

        lease = _enviar(a, "execution.lease.renew", {"execution_attempt_id": tentativa, "lease_id": commit["payload"]["lease_id"],
                                                     "renewal_sequence": 1, "running": False, "observed_at": _agora_texto()})
        assert lease["result"]["status"] == "active" and lease["result"]["renewal_sequence"] == 1

        _enviar(a, "execution.started", {"execution_offer_id": corpo["execution_offer_id"], "execution_attempt_id": tentativa,
                                         "started_at": _agora_texto()})
        assert tuple(_linha(sessao, "SELECT e.status, t.status, t.pool, t.enqueue_batch_id, a.status, a.machine_id, a.executor_id"
                                    " FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
                                    " JOIN orchestration_executions e ON e.id = t.execution_id WHERE a.id = :a", a=tentativa)) == (
            "running", "running", "interactive", execution_id, "running", machine_id, m.agent_id)

        # Print do passo: artifact.created → PUT autenticado → artifact.uploaded → imagem do passo.
        imagem = jpeg()
        criado = _enviar(a, "artifact.created", {"execution_attempt_id": tentativa, "name": "passos/img_ciclo.jpg",
                                                 "content_type": "image/jpeg", "size_bytes": len(imagem),
                                                 "sha256": hashlib.sha256(imagem).hexdigest()})["result"]
        assert criado["upload_url"] == f"/api/v1/agent-gateway/uploads/{criado['upload_session_id']}"
        assert cliente.put(criado["upload_url"], content=imagem).status_code == 401
        assert cliente.put(criado["upload_url"], content=imagem, headers=_cabecalho(token_do_outro)).status_code == 403
        subiu = cliente.put(criado["upload_url"], content=imagem, headers={**_cabecalho(token), "Content-Type": "image/jpeg"})
        assert subiu.status_code == 200, subiu.text
        _enviar(a, "artifact.uploaded", {"artifact_id": criado["artifact"]["id"], "execution_attempt_id": tentativa,
                                         "upload_session_id": criado["upload_session_id"], "size_bytes": len(imagem),
                                         "sha256": hashlib.sha256(imagem).hexdigest()})
        assert tuple(_linha(sessao, "SELECT status, origem FROM step_images WHERE imagem_id = 'img_ciclo'"
                                    " AND execution_attempt_id = :a", a=tentativa)) == ("pronta", "agente")

        r = Roteiro(datetime.now(UTC))
        r.emitir("item.iniciado", item="100", rotulo="Empresa 100", grupo="100", configuracao={"separar_por_custo": False})
        r.etapa("trocar_empresa", 1, item="100")
        _passo(r, rotulo="Abriu a empresa", tipo="abriu", imagem_id="img_ciclo", item="100")
        r.emitir("item.concluido", item="100", situacao="ok", resumo="TXT gerado")
        r.emitir("item.iniciado", item="5081", rotulo="Empresa 5081", grupo="100", configuracao={"separar_por_custo": True})
        r.emitir("item.concluido", item="5081", situacao="ok", resumo="TXT gerado")
        r.emitir("execucao.concluida", situacao="ok", resumo="2 empresas")
        lote = _enviar(a, "execution.event.batch", {"execution_attempt_id": tentativa, "events": [
            {"event_id": f"evt_{uuid.uuid4().hex}", "event_sequence": n, "event_type": "automation.event",
             "occurred_at": e["occurred_at"], "payload": e} for n, e in enumerate(r.eventos, start=1)]})
        assert lote["result"]["accepted_events"] == len(r.eventos)

        fim = len(r.eventos) + 1
        _enviar(a, "execution.completed", {"execution_attempt_id": tentativa, "event_id": f"evt_{uuid.uuid4().hex}",
                                           "event_sequence": fim, "occurred_at": _agora_texto(), "exit_code": 0,
                                           "result": {"situacao": "ok", "resumo": "2 empresas"},
                                           "resource_usage": {"duration_ms": 1200}})

    assert tuple(_linha(sessao, "SELECT e.status, t.status, a.status, a.error_code FROM execution_attempts a"
                                " JOIN task_executions t ON t.id = a.task_execution_id"
                                " JOIN orchestration_executions e ON e.id = t.execution_id WHERE a.id = :a", a=tentativa)) == (
        "succeeded", "succeeded", "succeeded", None)
    assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE execution_attempt_id = :a AND status = 'active'",
                  a=tentativa)[0] == 0
    assert _linha(sessao, "SELECT count(*) FROM resource_reservations WHERE execution_attempt_id = :a"
                          " AND status IN ('pending', 'active')", a=tentativa)[0] == 0
    assert _linha(sessao, "SELECT status FROM execution_leases WHERE execution_attempt_id = :a", a=tentativa)[0] == "completed"
    assert {i[0]: i[1] for i in sessao.execute(text("SELECT item_key, status FROM execution_items WHERE task_execution_id = :t"),
                                                {"t": job_id})} == {"100": "ok", "5081": "ok"}
    print("\nciclo do modo agente pelo WebSocket: oferta (contrato, input_summary 2, pacote sem URL) -> commit (600 s)"
          " -> entrada igual à do direto -> pacote sha256 -> lease -> started -> print autenticado -> eventos ->"
          " completed ok; execução fechada e travas, reservas e lease liberados")


# --------------------------------------------------------------------------- fim pela situação (D1, D2)


def test_execucao_da_fila_com_dois_jobs_fecha_so_no_ultimo_e_pela_situacao(cliente, sessao) -> None:
    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao)
    pedido = _pedir(cliente, version_id, [_item("7001", "7001"), _item("7002", "7002")])
    execution_id = pedido["execution_id"]
    jobs = [j["job_id"] for j in pedido["jobs"]]
    sessao.execute(text("UPDATE orchestration_executions SET origin = 'pendencia' WHERE id = :e"), {"e": execution_id})
    sessao.commit()

    oferta = _oferecer(sessao, *jobs)
    primeiro = oferta["task_execution_id"]
    segundo = next(j for j in jobs if j != primeiro)
    assert _aceitar(sessao, ag, oferta)["execution_id"] == execution_id
    _comecar(sessao, ag, oferta)
    assert _linha(sessao, "SELECT status FROM orchestration_executions WHERE id = :e", e=execution_id)[0] == "running"
    # O Agent termina sem erro de processo, mas a automação declarou erro: o job falha e a execução segue.
    _terminar(sessao, ag, oferta["execution_attempt_id"], result={"situacao": "erro", "resumo": "Domínio fechou"})
    assert tuple(_linha(sessao, "SELECT t.status, t.failure_summary, e.status FROM task_executions t"
                                " JOIN orchestration_executions e ON e.id = t.execution_id WHERE t.id = :t", t=primeiro)) == (
        "failed", "Domínio fechou", "running")
    assert _linha(sessao, "SELECT status, error_message FROM execution_attempts WHERE id = :a",
                  a=oferta["execution_attempt_id"])[0] == "failed"

    # A máquina ficou livre: o segundo job vai, termina com atenção (conclui) e fecha a execução.
    oferta = _oferecer(sessao, segundo)
    _aceitar(sessao, ag, oferta)
    _comecar(sessao, ag, oferta)
    _terminar(sessao, ag, oferta["execution_attempt_id"], result={"situacao": "atencao", "resumo": "1 rubrica"})
    assert _linha(sessao, "SELECT status FROM task_executions WHERE id = :t", t=segundo)[0] == "succeeded"
    assert _linha(sessao, "SELECT status FROM orchestration_executions WHERE id = :e", e=execution_id)[0] == "partially_succeeded"
    # Repetir o mesmo fim não muda nada (idempotente).
    _terminar(sessao, ag, oferta["execution_attempt_id"], result={"situacao": "atencao", "resumo": "1 rubrica"})
    print("\nfila com 2 jobs no modo agente: origem 'pendencia' e 'queued' não quebram; erro declarado falha só o job;"
          " a execução fecha no último (parcial)")


@pytest.mark.parametrize("tipo,situacao,esperado,da_execucao", [
    ("execution.completed", None, "succeeded", "succeeded"),
    ("execution.completed", "interrompida", "cancelled", "cancelled"),
    ("execution.failed", None, "failed", "failed"),
    ("execution.cancelled", None, "cancelled", "cancelled"),
    # A execução soma os jobs como no modo direto (situacao_geral): tempo esgotado conta como falha.
    ("execution.timed_out", None, "timed_out", "failed"),
])
def test_fim_de_cada_tipo(cliente, sessao, tipo: str, situacao: str | None, esperado: str, da_execucao: str) -> None:
    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao)
    job_id = _pedir(cliente, version_id, [_item("7101", "7101")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    _aceitar(sessao, ag, oferta)
    _comecar(sessao, ag, oferta)
    extra: dict[str, Any] = {"result": {"situacao": situacao}} if situacao else {}
    if tipo == "execution.failed":
        extra["error"] = {"code": "PROCESS_EXITED", "message": "O processo saiu com 3"}
    _terminar(sessao, ag, oferta["execution_attempt_id"], tipo, **extra)
    linha = _linha(sessao, "SELECT a.status, a.error_code, t.status, e.status, a.machine_id FROM execution_attempts a"
                           " JOIN task_executions t ON t.id = a.task_execution_id JOIN orchestration_executions e"
                           " ON e.id = t.execution_id WHERE a.id = :a", a=oferta["execution_attempt_id"])
    assert (linha[0], linha[2], linha[3], linha[4]) == (esperado, esperado, da_execucao, ag.machine_id)
    if tipo == "execution.failed":
        assert linha[1] == "PROCESS_EXITED"
    assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE execution_attempt_id = :a AND status = 'active'",
                  a=oferta["execution_attempt_id"])[0] == 0


def test_parada_local_tardia_preserva_tentativa_perdida_e_confirma_reenvio(cliente, sessao) -> None:
    from gateway.agent_gateway.message_router import route_agent_message
    from modules.dispatch.infrastructure.adapters import build_dispatch_adapters
    from modules.orchestration.application.use_cases import DetectLostAttempts

    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao)
    job_id = _pedir(cliente, version_id, [_item("7101", "7101")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    _aceitar(sessao, ag, oferta)
    _comecar(sessao, ag, oferta)
    tentativa = oferta["execution_attempt_id"]
    sessao.execute(text(
        "UPDATE execution_leases SET status='suspect', expires_at=now()-interval '2 minutes',"
        " grace_until=now()-interval '1 minute' WHERE execution_attempt_id=:id"
    ), {"id": tentativa})
    sessao.commit()
    d = build_dispatch_adapters(sessao)
    DetectLostAttempts(d.executions, d.tasks, d.attempts, d.leases, d.retry_schedules, d.reservations,
                       d.locks, d.outbox, d.transaction).execute()
    pedido = f"stop_{uuid.uuid4().hex}"
    envelope = _envelope(ag, "execution.cancelled", {
        "execution_attempt_id": tentativa, "event_id": f"evt_{uuid.uuid4().hex}",
        "event_sequence": 1, "occurred_at": _agora_texto(), "result": {"situacao": "interrompida"},
        "parada_local": {"id": pedido, "sid": "S-1-5-21-123", "operador": "42", "pedido_em": _agora_texto()},
    })
    original = route_agent_message(sessao, envelope)
    assert original.result == {"parada_local": {"tentativa": tentativa, "pedido": pedido, "estado_oficial": "lost"}}
    repetida = route_agent_message(sessao, envelope)
    assert repetida.duplicate and repetida.result == original.result
    assert _linha(sessao, "SELECT status FROM execution_attempts WHERE id=:a", a=tentativa)[0] == "lost"


# --------------------------------------------------------------------------- capacidade: recusa volta para a fila


def test_recusa_devolve_o_job_a_fila_com_espera_e_sem_excluir_o_agent(cliente, sessao) -> None:
    from modules.dispatch.api.fila import despachar_agora

    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao)
    # O Agent ainda não informou capacidade nenhuma: a política do administrador (máquina) manda.
    sessao.execute(text("UPDATE agent_pools SET is_current = false WHERE agent_id = :a"), {"a": ag.agent_id})
    sessao.commit()
    job_id = _pedir(cliente, version_id, [_item("7201", "7201")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    # Enquanto a oferta corre, o job fica liberado só para este Agent: a fila não o entrega de novo.
    assert _linha(sessao, "SELECT status FROM task_executions WHERE id = :t", t=job_id)[0] == "ready"
    assert [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_id] == []

    _rotear(sessao, ag, "execution.rejected", {"execution_offer_id": oferta["execution_offer_id"],
                                               "execution_attempt_id": oferta["execution_attempt_id"],
                                               "rejection_code": "AGENT_OVERLOADED", "rejected_at": _agora_texto(),
                                               "rejection_details": {"pool": "interactive", "used": 1}})
    status, disponivel, requisitos = _linha(sessao, "SELECT status, available_at, requirements_snapshot FROM task_executions"
                                                    " WHERE id = :t", t=job_id)
    assert status == "queued" and disponivel > datetime.now(UTC)
    assert "dispatch" not in requisitos
    assert not any(isinstance(r, dict) and r.get("scope") == "maquina_tela" for r in requisitos.get("exclusive_resources") or [])
    assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE execution_attempt_id = :a AND status = 'active'",
                  a=oferta["execution_attempt_id"])[0] == 0
    # Nada de reenvio imediato: o despacho seguinte não entrega o job enquanto a espera não passa.
    assert [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_id] == []
    assert _linha(sessao, "SELECT count(*) FROM execution_offers o JOIN execution_attempts a ON a.id = o.execution_attempt_id"
                          " WHERE a.task_execution_id = :t", t=job_id)[0] == 1

    # Passada a espera, a fila entrega de novo e o mesmo Agent recebe outra oferta (recusa não é falha).
    sessao.execute(text("UPDATE task_executions SET available_at = now() - interval '1 second' WHERE id = :t"), {"t": job_id})
    sessao.commit()
    nova = _oferecer(sessao, job_id)
    assert nova["execution_attempt_id"] != oferta["execution_attempt_id"]
    print("\nrecusa por capacidade: job de volta à fila com espera, sem trava; nada de reenvio na hora; depois da espera,"
          " nova oferta ao mesmo Agent")


def test_recusa_implantacao_pendente_nao_e_falha_e_o_job_volta(cliente, sessao) -> None:
    """Fase 4: a versão ainda não está disponível na máquina (implantação em andamento, reprovada ou configuração a
    testar de novo). Como as outras recusas: a oferta fica recusada e o job volta para a fila, sem falha nem trava."""
    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao)
    job_id = _pedir(cliente, version_id, [_item("7251", "7251")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    _rotear(sessao, ag, "execution.rejected", {"execution_offer_id": oferta["execution_offer_id"],
                                               "execution_attempt_id": oferta["execution_attempt_id"],
                                               "rejection_code": "IMPLANTACAO_PENDENTE", "rejected_at": _agora_texto()})
    status, disponivel, falha = _linha(sessao, "SELECT status, available_at, last_scheduling_failure FROM task_executions"
                                               " WHERE id = :t", t=job_id)
    assert status == "queued" and disponivel > datetime.now(UTC)
    assert falha["rejection_code"] == "IMPLANTACAO_PENDENTE"
    assert _linha(sessao, "SELECT status, rejection_code FROM execution_offers WHERE id = :o",
                  o=oferta["execution_offer_id"]) == ("rejected", "IMPLANTACAO_PENDENTE")
    assert _linha(sessao, "SELECT status FROM execution_attempts WHERE id = :a",
                  a=oferta["execution_attempt_id"])[0] == "rejected"
    assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE execution_attempt_id = :a AND status = 'active'",
                  a=oferta["execution_attempt_id"])[0] == 0


def test_oferta_vencida_tambem_volta_com_espera(cliente, sessao) -> None:
    from modules.dispatch.application.use_cases import ExpireExecutionOffer
    from modules.dispatch.infrastructure.adapters import build_dispatch_adapters

    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao)
    job_id = _pedir(cliente, version_id, [_item("7301", "7301")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    sessao.execute(text("UPDATE execution_offers SET expires_at = now() - interval '1 second' WHERE id = :o"),
                   {"o": oferta["execution_offer_id"]})
    sessao.commit()
    d = build_dispatch_adapters(sessao)
    ExpireExecutionOffer(d.attempts, d.tasks, d.offers, d.reservations, d.locks, d.outbox, d.transaction).execute_due()
    status, disponivel = _linha(sessao, "SELECT status, available_at FROM task_executions WHERE id = :t", t=job_id)
    assert status == "queued" and disponivel > datetime.now(UTC)
    assert _linha(sessao, "SELECT status FROM execution_attempts WHERE id = :a", a=oferta["execution_attempt_id"])[0] == "expired"


# --------------------------------------------------------------------------- rotas HTTPS da tentativa


def test_rotas_da_tentativa_recusam_quem_nao_e_dono(cliente, sessao) -> None:
    _, version_id, _, sha256, conteudo = _automacao_com_pacote(sessao)
    ag, token = _agent_com_sessao(cliente, sessao)
    outro, token_do_outro = _agent_com_sessao(cliente, sessao, recebe_jobs=False)
    job_id = _pedir(cliente, version_id, [_item("7401", "7401")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    tentativa = oferta["execution_attempt_id"]

    for rota in ("input", "package"):
        url = f"{BASE}/attempts/{tentativa}/{rota}"
        assert cliente.get(url).status_code == 401
        assert cliente.get(url, headers={"Authorization": "Bearer ast_inventado"}).status_code == 401
        assert cliente.get(url, headers=_cabecalho(token_do_outro)).status_code == 403
        assert cliente.get(f"{BASE}/attempts/att_naoexiste/{rota}", headers=_cabecalho(token)).status_code == 403
    assert cliente.get(f"{BASE}/attempts/{tentativa}/input", headers=_cabecalho(token)).status_code == 409
    pacote = cliente.get(f"{BASE}/attempts/{tentativa}/package", headers=_cabecalho(token))
    assert pacote.status_code == 200 and pacote.content == conteudo and pacote.headers["x-content-sha256"] == sha256
    _aceitar(sessao, ag, oferta)
    assert cliente.get(f"{BASE}/attempts/{tentativa}/input", headers=_cabecalho(token)).status_code == 200
    _terminar(sessao, ag, tentativa, "execution.cancelled")
    assert cliente.get(f"{BASE}/attempts/{tentativa}/input", headers=_cabecalho(token)).status_code == 409
    assert cliente.get(f"{BASE}/attempts/{tentativa}/package", headers=_cabecalho(token)).status_code == 409
    recusas = sessao.execute(text("SELECT metadata->>'motivo' FROM audit_events WHERE action = 'agent.tentativa.recusada'"
                                  " AND resource_id = :a ORDER BY occurred_at"), {"a": tentativa}).scalars().all()
    assert "tentativa de outro executor" in recusas and "tentativa em offered" in recusas
    assert outro.agent_id != ag.agent_id
    print("\nrotas da tentativa: 401 sem sessão, 403 de outro Agent e inexistente, 409 fora do estado; recusas auditadas")


def test_sessao_de_outra_instancia_do_mesmo_agent_nao_serve(cliente, sessao) -> None:
    _, version_id, *_ = _automacao_com_pacote(sessao)
    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    abrir_sessao(cliente, m, instancia)
    sessao.execute(text("INSERT INTO agent_instances (id, agent_id, process_started_at, connected_at, negotiated_protocol_version)"
                        " VALUES (:i, :a, now(), now(), '1.0')"), {"i": instancia, "a": m.agent_id})
    sessao.execute(text("UPDATE agents SET connectivity_status = 'online', protocol_version = '1.0' WHERE id = :a"),
                   {"a": m.agent_id})
    sessao.commit()
    machine_id = _linha(sessao, "SELECT machine_id FROM agents WHERE id = :a", a=m.agent_id)[0]
    ag = Agente(m.agent_id, instancia, machine_id)
    _rotear(sessao, ag, "agent.heartbeat", _heartbeat(interactive_session=SESSAO_DE_TELA))
    job_id = _pedir(cliente, version_id, [_item("7501", "7501")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    _aceitar(sessao, ag, oferta)
    outra = abrir_sessao(cliente, m, f"agi_{uuid.uuid4().hex[:20]}").json()["token"]
    assert cliente.get(f"{BASE}/attempts/{oferta['execution_attempt_id']}/input", headers=_cabecalho(outra)).status_code == 403


# --------------------------------------------------------------------------- upload autenticado


def _artefato(sessao, ag: Agente, tentativa: str, nome: str, conteudo: bytes) -> dict[str, Any]:
    resultado = _rotear(sessao, ag, "artifact.created", {"execution_attempt_id": tentativa, "name": nome,
                                                         "content_type": "image/jpeg", "size_bytes": len(conteudo),
                                                         "sha256": hashlib.sha256(conteudo).hexdigest()})
    assert resultado["upload_url"].startswith("/api/v1/agent-gateway/uploads/")
    return resultado


def test_upload_do_agent_exige_a_sessao_de_quem_abriu(cliente, sessao) -> None:
    from tests.db.test_fase4_acompanhar import jpeg

    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, token = _agent_com_sessao(cliente, sessao)
    _, token_do_outro = _agent_com_sessao(cliente, sessao, recebe_jobs=False)
    job_id = _pedir(cliente, version_id, [_item("7601", "7601")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    _aceitar(sessao, ag, oferta)
    _comecar(sessao, ag, oferta)
    tentativa = oferta["execution_attempt_id"]
    imagem = jpeg()

    criado = _artefato(sessao, ag, tentativa, "passos/img_up1.jpg", imagem)
    url = criado["upload_url"]
    assert cliente.put(url, content=imagem).status_code == 401
    assert cliente.put(url, content=imagem, headers=_cabecalho(token_do_outro)).status_code == 403
    assert cliente.put(f"{BASE}/uploads/naoexiste", content=imagem, headers=_cabecalho(token)).status_code == 403
    assert cliente.put(url, content=imagem, headers=_cabecalho(token)).status_code == 200
    _rotear(sessao, ag, "artifact.uploaded", {"artifact_id": criado["artifact"]["id"], "execution_attempt_id": tentativa,
                                              "upload_session_id": criado["upload_session_id"], "size_bytes": len(imagem),
                                              "sha256": hashlib.sha256(imagem).hexdigest()})
    assert tuple(_linha(sessao, "SELECT status, origem FROM step_images WHERE imagem_id = 'img_up1'"
                                " AND execution_attempt_id = :a", a=tentativa)) == ("pronta", "agente")
    # Artefato já disponível não é sobrescrito.
    assert cliente.put(url, content=b"outro conteudo", headers=_cabecalho(token)).status_code == 409

    vencido = _artefato(sessao, ag, tentativa, "passos/img_up2.jpg", imagem)
    sessao.execute(text("UPDATE upload_sessions SET expires_at = now() - interval '1 minute' WHERE id = :u"),
                   {"u": vencido["upload_session_id"]})
    sessao.commit()
    assert cliente.put(vencido["upload_url"], content=imagem, headers=_cabecalho(token)).status_code == 422

    dono = _linha(sessao, "SELECT opened_by_type, agent_id, agent_instance_id FROM upload_sessions WHERE id = :u",
                  u=criado["upload_session_id"])
    assert tuple(dono) == ("agent", ag.agent_id, ag.instance_id)
    # A rota antiga do Storage não serve para a sessão aberta pelo Agent (o dono é outro).
    assert cliente.put(f"/api/v1/artifacts/uploads/{vencido['upload_session_id']}/bytes", content=imagem).status_code == 403
    print("\nupload do Agent: 401 sem sessão, 403 outro Agent e sessão inexistente, 200 do dono (vira imagem do passo),"
          " 409 sobrescrever disponível, 422 vencida; a rota antiga não aceita a sessão do Agent")


def test_upload_pela_rota_antiga_so_do_proprio_usuario(cliente, sessao) -> None:
    from tests.db.semente import agente, execucao, maquina, tentativa_agente

    _, version_id = automacao(sessao)
    _, job_id = execucao(sessao, version_id, datetime.now(UTC))
    tentativa = tentativa_agente(sessao, job_id, agente(sessao, maquina(sessao)))
    aberto = cliente.post("/api/v1/artifacts/initiate-upload", json={"execution_attempt_id": tentativa, "name": "relatorio.txt",
                                                                    "content_type": "text/plain", "size_bytes": 3})
    assert aberto.status_code == 201, aberto.text
    sessao_upload = aberto.json()["upload_session_id"]
    assert aberto.json()["upload_url"].endswith(f"/api/v1/artifacts/uploads/{sessao_upload}/bytes")
    assert tuple(_linha(sessao, "SELECT opened_by_type, created_by FROM upload_sessions WHERE id = :u", u=sessao_upload)) == (
        "user", "1")
    assert cliente.put(f"/api/v1/artifacts/uploads/{sessao_upload}/bytes", content=b"abc").status_code == 200
    # Outro usuário logado não envia na sessão de quem abriu.
    from types import SimpleNamespace

    from modules.access.api.dependencies import get_current_user

    cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=2, role=SimpleNamespace(slug="admin"))
    try:
        assert cliente.put(f"/api/v1/artifacts/uploads/{sessao_upload}/bytes", content=b"abc").status_code == 403
    finally:
        cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, role=SimpleNamespace(slug="admin"))


def test_reconciliacao_aplica_o_fim_que_o_agent_ja_conhecia(cliente, sessao) -> None:
    """Depois de reconectar, o ``agent.sync_state`` traz um fim que o Portal não recebeu: o mesmo fim
    do terminal (situação declarada, job e execução fechados)."""
    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao)
    job_id = _pedir(cliente, version_id, [_item("7701", "7701")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    _aceitar(sessao, ag, oferta)
    resultado = _rotear(sessao, ag, "agent.sync_state", {"observed_at": _agora_texto(), "reason": "connected",
                                                         "running_executions": [{
                                                             "execution_attempt_id": oferta["execution_attempt_id"],
                                                             "state": "succeeded", "started_at": _agora_texto(timedelta(seconds=-30)),
                                                             "occurred_at": _agora_texto(), "exit_code": 0,
                                                             "result": {"situacao": "atencao", "resumo": "1 rubrica"}}]})
    assert resultado["summary"]["LOCAL_AHEAD"] == 1, resultado
    assert tuple(_linha(sessao, "SELECT a.status, t.status, e.status FROM execution_attempts a JOIN task_executions t"
                                " ON t.id = a.task_execution_id JOIN orchestration_executions e ON e.id = t.execution_id"
                                " WHERE a.id = :a", a=oferta["execution_attempt_id"])) == ("succeeded", "succeeded", "succeeded")


def test_reconciliacao_com_tentativa_que_o_portal_nao_conhece_responde_sem_erro(cliente, sessao) -> None:
    """O retrato pode citar uma tentativa (e um lease) que o Portal não tem. Antes, o registro da
    reconciliação apontava para ela, a chave estrangeira quebrava e o ``agent.sync_state`` voltava como
    erro interno para sempre (o Agent reenvia o mesmo retrato). Achado pelo teste de ponta a ponta."""
    ag, _ = _agent_com_sessao(cliente, sessao, recebe_jobs=False)
    desconhecida = f"att_{uuid.uuid4().hex}"
    resultado = _rotear(sessao, ag, "agent.sync_state", {
        "observed_at": _agora_texto(), "reason": "connected",
        "running_executions": [{"execution_attempt_id": desconhecida, "state": "running",
                                "started_at": _agora_texto(timedelta(minutes=-5))}],
        "leases": [{"lease_id": f"lea_{uuid.uuid4().hex}", "execution_attempt_id": desconhecida, "state": "active"}]})
    assert resultado["summary"]["REQUIRES_INTERVENTION"] == 1, resultado
    assert resultado["decisions"][0]["reason"] == "PORTAL_ATTEMPT_NOT_FOUND"
    registros = sessao.execute(text("SELECT kind, execution_attempt_id, details->>'execution_attempt_id', status"
                                    " FROM reconciliation_records WHERE agent_id = :a ORDER BY kind"),
                               {"a": ag.agent_id}).all()
    assert [tuple(r) for r in registros] == [
        ("agent.sync_state.execution", None, desconhecida, "needs_attention"),
        ("agent.sync_state.lease", None, desconhecida, "needs_attention"),
    ]


def test_event_id_do_agent_vale_dentro_da_tentativa(cliente, sessao) -> None:
    """O contrato numera os eventos por tentativa (o exemplo usa ``evt_0001``) e aceita ``event_id`` de até
    128 caracteres. Antes, o id do Agent era a chave global da tabela (até 80): o segundo ``evt_0001`` do
    Portal, de outra tentativa, quebrava a chave e o lote voltava como erro interno para sempre. Achado
    pelo teste de ponta a ponta (dois testes usando os mesmos ids)."""
    from tests.db.semente import execucao, tentativa_agente

    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag, _ = _agent_com_sessao(cliente, sessao, recebe_jobs=False)
    longo = "evt_" + "x" * 124
    tentativas = []
    for _ in range(2):
        _, job = execucao(sessao, version_id, datetime.now(UTC))
        tentativa = tentativa_agente(sessao, job, ag)
        lote = {"execution_attempt_id": tentativa, "events": [
            {"event_id": event_id, "event_sequence": n, "event_type": "log", "level": "INFO", "occurred_at": _agora_texto(),
             "payload": {"message": f"evento {n}"}} for n, event_id in enumerate(("evt_0001", "evt_0002", longo), start=1)]}
        assert _rotear(sessao, ag, "execution.event.batch", lote)["accepted_events"] == 3
        repetido = _rotear(sessao, ag, "execution.event.batch", lote)  # outro message_id: idempotente pela sequência
        assert repetido["accepted_events"] == 0 and repetido["duplicate_events"] == 3
        tentativas.append(tentativa)
    ids = sessao.execute(text("SELECT execution_attempt_id, id FROM execution_events WHERE execution_attempt_id = ANY(:t)"
                              " ORDER BY execution_attempt_id, event_sequence"), {"t": tentativas}).all()
    assert len(ids) == 6 and len({i[1] for i in ids}) == 6
    assert all(len(i[1]) <= 80 for i in ids)
    assert f"{tentativas[0]}:evt_0001" in {i[1] for i in ids}


def test_pedidos_da_automacao_pelo_agent_so_da_tentativa_ativa(cliente, sessao) -> None:
    """Fase 5, etapa 3: segredos e e-mail do modo agente, pelo núcleo, com a sessão dele e o escopo da tentativa."""
    import uuid

    automation_id, version_id, _, _, _ = _automacao_com_pacote(sessao)
    ag, token = _agent_com_sessao(cliente, sessao)
    _, token_do_outro = _agent_com_sessao(cliente, sessao, recebe_jobs=False)
    chave = f"eco.agente_{uuid.uuid4().hex[:6]}"
    sid = cliente.post("/api/v1/secrets", json={"key": chave, "name": "Senha do teste", "value": "Valor-Do-Agente-1"}).json()["secret"]["id"]
    assert cliente.post(f"/api/v1/segredos/da-automacao/{automation_id}/{sid}").status_code == 204
    job_id = _pedir(cliente, version_id, [_item("7501", "7501")])["jobs"][0]["job_id"]
    oferta = _oferecer(sessao, job_id)
    tentativa = oferta["execution_attempt_id"]
    segredos = f"{BASE}/attempts/{tentativa}/segredos"
    email = {"para": ["x@fora-da-lista.com"], "assunto": "teste", "texto": "oi"}

    assert cliente.post(segredos, json={"chaves": [chave]}).status_code == 401
    assert cliente.post(segredos, json={"chaves": [chave]}, headers=_cabecalho(token_do_outro)).status_code == 403
    assert cliente.post(segredos, json={"chaves": [chave]}, headers=_cabecalho(token)).status_code == 409  # só oferecida
    _aceitar(sessao, ag, oferta)
    _comecar(sessao, ag, oferta)

    entregue = cliente.post(segredos, json={"chaves": [chave, "nao.ligado"]}, headers=_cabecalho(token))
    assert entregue.status_code == 200 and entregue.headers["cache-control"] == "no-store", entregue.text
    assert entregue.json()["segredos"][chave] == {"campos": {"valor": "Valor-Do-Agente-1"}, "ocultos": ["valor"]}
    assert set(entregue.json()["negados"]) == {"nao.ligado"}
    quem = sessao.execute(text("SELECT actor_type, actor_id FROM audit_events WHERE action = 'segredo.entregue'"
                               " AND metadata->>'tentativa' = :a"), {"a": tentativa}).one()
    assert tuple(quem) == ("agent", ag.agent_id)

    recusado = cliente.post(f"{BASE}/attempts/{tentativa}/emails", json=email, headers=_cabecalho(token))
    assert recusado.status_code == 422 and "domínio não permitido" in recusado.json()["motivo"], recusado.text
    registro = cliente.post(f"{BASE}/attempts/{tentativa}/emails/registro", json={**email, "meio": "outlook"}, headers=_cabecalho(token))
    assert registro.status_code == 201 and registro.json()["situacao"] == "enviado_pela_maquina", registro.text

    _terminar(sessao, ag, tentativa, "execution.completed")
    assert cliente.post(segredos, json={"chaves": [chave]}, headers=_cabecalho(token)).status_code == 409
    assert cliente.post(f"{BASE}/attempts/{tentativa}/emails", json=email, headers=_cabecalho(token)).status_code == 409
    print("\npedidos do modo agente: 401/403/409 fora da tentativa ativa; segredo entregue com o Agent na auditoria;"
          " e-mail pela mesma regra do modo direto")
