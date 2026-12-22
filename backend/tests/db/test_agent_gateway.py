"""Gateway robusto do Agent (Fase 1, Pacote C), pelo WebSocket em processo e no PostgreSQL de teste.

Mensagem fora do contrato recebe ``portal.error`` e a conexão continua; só fecham autenticação,
handshake, identidade, protocolo, quadro grande, binário e recusas demais. Limite por segundo,
lote de 1 MB, inbox que repete o mesmo ack, comandos com validade, reenvio com espera crescente,
presos à instância e substituídos pela configuração nova. Tudo o que o Portal manda é conferido
contra ``contracts/`` (a suíte roda com a saída estrita).
"""

from __future__ import annotations

import contextlib
import json
import queue
import threading
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from modules.shared.infrastructure.contracts import AGENT_TO_PORTAL, PORTAL_TO_AGENT, validate_document, validate_message
from tests.db.semente import Agente, agente, automacao, execucao, maquina, tentativa_agente
from tests.db.test_agent_cadastro import (  # noqa: F401 - _limite_de_agents_folgado é fixture autouse
    BASE,
    Maquina,
    _limite_de_agents_folgado,
    abrir_sessao,
    aprovar,
    pedir_cadastro,
)

URL = f"{BASE}/connect"


def _agora_texto(delta: timedelta = timedelta()) -> str:
    return (datetime.now(UTC) + delta).isoformat().replace("+00:00", "Z")


class AgentNoWebSocket:
    """O lado do Agent numa conexão em processo: uma thread lê tudo numa fila (``receive`` do
    TestClient não tem prazo) e cada mensagem do Portal é conferida contra o contrato."""

    def __init__(self, ws: Any, m: Maquina, instancia: str) -> None:
        self.ws, self.m, self.instancia = ws, m, instancia
        self.fila: queue.Queue[dict[str, Any]] = queue.Queue()
        self.violacoes: list[str] = []
        self.guardados: list[dict[str, Any]] = []  # comandos que chegaram enquanto se esperava uma resposta
        self.conectado: dict[str, Any] | None = None
        threading.Thread(target=self._ler, daemon=True).start()

    def _ler(self) -> None:
        while True:
            try:
                mensagem = self.ws.receive()
            except Exception as exc:  # noqa: BLE001
                self.fila.put({"type": "erro", "erro": repr(exc)})
                return
            if mensagem.get("type") == "websocket.send" and mensagem.get("text") is not None:
                corpo = json.loads(mensagem["text"])
                erro = validate_message(corpo, PORTAL_TO_AGENT)
                if erro is not None:
                    self.violacoes.append(f"{corpo.get('message_type')}: {erro.code} {erro.path} {erro.message}")
                self.fila.put({"type": "mensagem", "corpo": corpo})
            else:
                self.fila.put(mensagem)
                if mensagem.get("type") == "websocket.close":
                    return

    def envelope(self, message_type: str, payload: dict[str, Any], *, message_id: str | None = None,
                 sent_at: str | None = None, **campos: Any) -> dict[str, Any]:
        return {"protocol_version": "1.0", "message_id": message_id or f"msg_{uuid.uuid4().hex}",
                "message_type": message_type, "sent_at": sent_at or _agora_texto(), "agent_id": self.m.agent_id,
                "agent_instance_id": self.instancia, "payload": payload, **campos}

    def enviar(self, message_type: str, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        envelope = self.envelope(message_type, payload, **kwargs)
        self.ws.send_text(json.dumps(envelope))
        return envelope

    def receber(self, segundos: float = 15.0) -> dict[str, Any]:
        try:
            item = self.fila.get(timeout=segundos)
        except queue.Empty:
            raise AssertionError(f"nada chegou em {segundos}s") from None
        if item["type"] == "erro":
            raise AssertionError(item["erro"])
        return item

    def mensagem(self, segundos: float = 15.0) -> dict[str, Any]:
        item = self.receber(segundos)
        assert item["type"] == "mensagem", item
        return item["corpo"]

    def resposta(self, enviada: dict[str, Any]) -> dict[str, Any]:
        """A resposta (ack ou erro) da mensagem enviada; comandos que chegarem no meio ficam guardados."""
        while True:
            corpo = self.mensagem()
            if corpo.get("correlation_id") == enviada["message_id"] and corpo["message_type"] in {"portal.ack", "portal.error"}:
                return corpo
            self.guardados.append(corpo)

    def fechamento(self, segundos: float = 15.0) -> tuple[list[dict[str, Any]], int]:
        """As mensagens até o fechamento e o código."""
        antes: list[dict[str, Any]] = []
        while True:
            item = self.receber(segundos)
            if item["type"] == "websocket.close":
                return antes, item.get("code", 1000)
            antes.append(item["corpo"])

    def nada_chega(self, segundos: float) -> None:
        with pytest.raises(queue.Empty):
            item = self.fila.get(timeout=segundos)
            raise AssertionError(f"chegou {item}")


def _connect(m: Maquina, instancia: str, **payload: Any) -> dict[str, Any]:
    return {"protocol_version": "1.0", "message_id": f"msg_{uuid.uuid4().hex}", "message_type": "agent.connect",
            "sent_at": _agora_texto(), "agent_id": m.agent_id, "agent_instance_id": instancia,
            "payload": {"agent_version": "0.1.0", "supported_protocol_versions": ["1.0"],
                        "started_at": _agora_texto(timedelta(seconds=-5)), "machine_name": m.nome,
                        "hostname": m.nome.lower(), **payload}}


@pytest.fixture
def gateway(engine, monkeypatch):
    import gateway.agent_gateway.endpoint as endpoint

    monkeypatch.setattr(endpoint, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    return endpoint


def _aprovado(cliente) -> Maquina:
    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    return m


@contextlib.contextmanager
def aberto(cliente, m: Maquina, instancia: str | None = None):
    """WebSocket aberto com a sessão, antes do handshake."""
    instancia = instancia or f"agi_{uuid.uuid4().hex[:20]}"
    token = abrir_sessao(cliente, m, instancia).json()["token"]
    with cliente.websocket_connect(URL, headers={"Authorization": f"Bearer {token}"}) as ws:
        agente_ws = AgentNoWebSocket(ws, m, instancia)
        yield agente_ws
    assert agente_ws.violacoes == [], agente_ws.violacoes


@contextlib.contextmanager
def conectado(cliente, m: Maquina | None = None, instancia: str | None = None):
    m = m or _aprovado(cliente)
    with aberto(cliente, m, instancia) as agente_ws:
        connect = _connect(m, agente_ws.instancia)
        agente_ws.ws.send_text(json.dumps(connect))
        resposta = agente_ws.mensagem()
        assert resposta["message_type"] == "agent.connected", resposta
        assert resposta["correlation_id"] == connect["message_id"]
        agente_ws.conectado = resposta
        yield agente_ws


def _heartbeat(**mudar: Any) -> dict[str, Any]:
    return {"observed_at": _agora_texto(), "health": "healthy", "resources": {"cpu_usage_percentage": 12.5},
            "pools": {"interactive": {"recommended_total": 1, "used": 0, "reserved": 0},
                      "browser": {"recommended_total": 1, "used": 0, "reserved": 0},
                      "background": {"recommended_total": 2, "used": 0, "reserved": 0}}, **mudar}


def _menores(endpoint, monkeypatch, **mudar: Any) -> None:
    limites = endpoint.load_gateway_limits()
    monkeypatch.setattr(endpoint, "load_gateway_limits", lambda: replace(limites, **mudar))


# --------------------------------------------------------------------------- antes de abrir


def test_sem_sessao_nao_abre_e_a_resposta_leva_o_portal_error(cliente, gateway) -> None:
    from starlette.testclient import WebSocketDenialResponse

    for cabecalho in ({}, {"Authorization": "Bearer ast_inventado"}):
        with pytest.raises(WebSocketDenialResponse) as recusa:
            with cliente.websocket_connect(URL, headers=cabecalho):
                pass
        assert recusa.value.status_code == 401
        corpo = recusa.value.json()
        assert corpo == {"code": "AUTHENTICATION_FAILED", "message": "Sessão do Agent inválida.", "retryable": False,
                         "fatal": True}
        assert validate_document("messages/portal-to-agent/portal-error.schema.json", corpo) is None
    print("\nantes do accept: HTTP 401 com o payload do portal.error AUTHENTICATION_FAILED (sem envelope)")


# --------------------------------------------------------------------------- recusa sem cair


def test_mensagem_ruim_recebe_portal_error_e_a_conexao_continua(cliente, gateway) -> None:
    with conectado(cliente) as a:
        assert a.conectado["payload"]["limits"]["max_frame_bytes"] == 1_048_576
        assert a.conectado["payload"]["minimum_supported_version"] == "1.0"

        a.ws.send_text("isto não é JSON")
        erro = a.mensagem()
        assert erro["message_type"] == "portal.error" and erro["payload"]["code"] == "ENVELOPE_INVALID"
        assert "correlation_id" not in erro

        casos = [
            (a.envelope("agent.heartbeat", _heartbeat(resources={"cpu_usage_percentage": 150})), "PAYLOAD_INVALID",
             "/payload/resources/cpu_usage_percentage"),
            (a.envelope("agent.inventado", {}), "MESSAGE_TYPE_NOT_SUPPORTED", "/message_type"),
            (a.envelope("execution.offer", {}), "MESSAGE_TYPE_NOT_SUPPORTED", "/message_type"),
            (a.envelope("agent.heartbeat", {**_heartbeat(), "enchimento": "x" * 30_000}), "MESSAGE_TOO_LARGE", None),
            (a.envelope("agent.heartbeat", _heartbeat(), sent_at=_agora_texto(timedelta(hours=-1))), "CLOCK_SKEW", "/sent_at"),
            (a.envelope("agent.connect", _connect(a.m, a.instancia)["payload"]), "STATE_CONFLICT", None),
            (a.envelope("agent.command.ack", {"command_id": "cmd_naoexiste", "command_sequence": 1, "status": "received"}),
             "NOT_FOUND", None),
            (a.envelope("agent.heartbeat", _heartbeat(), causation_id=None), "ENVELOPE_INVALID", "/causation_id"),
        ]
        for envelope, codigo, caminho in casos:
            a.ws.send_text(json.dumps(envelope))
            resposta = a.resposta(envelope)
            assert resposta["message_type"] == "portal.error", (codigo, resposta)
            assert resposta["payload"]["code"] == codigo, (codigo, resposta)
            assert resposta["payload"]["fatal"] is False
            if caminho:
                assert resposta["payload"]["path"] == caminho, resposta
        relogio = a.resposta(a.enviar("agent.heartbeat", _heartbeat(), sent_at=_agora_texto(timedelta(hours=-1))))
        assert relogio["payload"]["code"] == "CLOCK_SKEW" and relogio["payload"]["retryable"] is True

        batida = a.enviar("agent.heartbeat", _heartbeat())
        ack = a.resposta(batida)
        assert ack["message_type"] == "portal.ack"
        assert ack["payload"]["ok"] is True and ack["payload"]["duplicate"] is False
        assert ack["payload"]["message_type"] == "agent.heartbeat" and ack["payload"]["message_id"] == batida["message_id"]

        # Reenvio (outro sent_at): o mesmo ack, com duplicate.
        de_novo = a.enviar("agent.heartbeat", batida["payload"], message_id=batida["message_id"])
        assert a.resposta(de_novo)["payload"]["duplicate"] is True
        # O mesmo message_id com outro conteúdo: conflito.
        outro = a.enviar("agent.heartbeat", _heartbeat(health="degraded"), message_id=batida["message_id"])
        conflito = a.resposta(outro)
        assert conflito["payload"]["code"] == "MESSAGE_ID_CONFLICT"

        # Continua conectado.
        assert a.resposta(a.enviar("agent.heartbeat", _heartbeat()))["message_type"] == "portal.ack"
    print("\nrecusas sem cair: JSON ruim, payload, tipo desconhecido, tipo do outro sentido, grande para o tipo,"
          " relógio, connect repetido, comando de outro, causation null; repetição = mesmo ack com duplicate")


# --------------------------------------------------------------------------- o que fecha


def test_o_que_fecha_a_conexao(cliente, gateway, monkeypatch) -> None:
    m = _aprovado(cliente)

    with conectado(cliente, m) as a:
        a.ws.send_bytes(b"\x00\x01")
        assert a.fechamento()[1] == 1003

    with conectado(cliente, m) as a:
        a.ws.send_text("x" * (1_048_576 + 1))
        assert a.fechamento()[1] == 1009

    with conectado(cliente, m) as a:
        envelope = a.envelope("agent.heartbeat", _heartbeat())
        envelope["agent_instance_id"] = f"agi_{uuid.uuid4().hex[:20]}"
        a.ws.send_text(json.dumps(envelope))
        antes, codigo = a.fechamento()
        assert [r["payload"]["code"] for r in antes] == ["IDENTITY_MISMATCH"] and codigo == 1008
        assert antes[0]["payload"]["fatal"] is True and antes[0]["correlation_id"] == envelope["message_id"]

    with aberto(cliente, m) as a:  # a primeira mensagem não é o agent.connect
        envelope = a.enviar("agent.heartbeat", _heartbeat())
        antes, codigo = a.fechamento()
        assert [r["payload"]["code"] for r in antes] == ["HANDSHAKE_INVALID"] and codigo == 1008
        assert antes[0]["correlation_id"] == envelope["message_id"] and antes[0]["agent_id"] == m.agent_id

    with aberto(cliente, m) as a:  # connect fora do contrato (sem envelope completo)
        a.ws.send_text(json.dumps({"message_type": "agent.connect", "agent_id": m.agent_id}))
        antes, codigo = a.fechamento()
        assert [r["payload"]["code"] for r in antes] == ["HANDSHAKE_INVALID"] and codigo == 1008

    with aberto(cliente, m) as a:  # nenhuma versão de protocolo em comum
        a.ws.send_text(json.dumps(_connect(m, a.instancia, supported_protocol_versions=["2.0"])))
        antes, codigo = a.fechamento()
        assert [r["message_type"] for r in antes] == ["portal.error", "portal.disconnect"] and codigo == 4003
        assert antes[0]["payload"]["code"] == "PROTOCOL_NEGOTIATION_FAILED"
        assert antes[1]["payload"] == {"reason": "protocol_upgrade_required"}

    _menores(gateway, monkeypatch, handshake_timeout_seconds=1)
    with aberto(cliente, m) as a:  # o agent.connect não chega no prazo
        antes, codigo = a.fechamento()
        assert [r["payload"]["code"] for r in antes] == ["HANDSHAKE_INVALID"] and codigo == 1008
    print("\nfecham: binário 1003, quadro > 1 MiB 1009, identidade 1008, handshake 1008 (com portal.error),"
          " protocolo 4003 (com portal.disconnect), handshake fora do prazo 1008")


def test_limite_por_segundo_e_recusas_demais(cliente, gateway, monkeypatch) -> None:
    from gateway.agent_gateway.limits import RateLimit

    _menores(gateway, monkeypatch, rate_limit=RateLimit(messages_per_second=1, burst_messages=3,
                                                         bytes_per_second=1_000_000, burst_bytes=1_000_000),
             refusals_before_disconnect=6)
    with conectado(cliente) as a:
        enviadas = [a.enviar("agent.heartbeat", _heartbeat()) for _ in range(5)]
        respostas = [a.resposta(e) for e in enviadas]
        assert [r["message_type"] for r in respostas[:3]] == ["portal.ack"] * 3
        limitadas = [r for r in respostas[3:] if r["message_type"] == "portal.error"]
        assert limitadas and all(r["payload"]["code"] == "RATE_LIMITED" and r["payload"]["retry_after_ms"] > 0
                                 and r["payload"]["retryable"] is True for r in limitadas)
        # Mais recusas até a sexta na janela: portal.disconnect too_many_errors e 4008.
        for _ in range(6 - len(limitadas)):
            a.ws.send_text("lixo")
        antes, codigo = a.fechamento()
        assert codigo == 4008
        assert antes[-1]["message_type"] == "portal.disconnect" and antes[-1]["payload"] == {"reason": "too_many_errors"}
        assert all(r["message_type"] == "portal.error" for r in antes[:-1])
    print(f"\nlimite por segundo: {len(limitadas)} RATE_LIMITED com retry_after_ms; 6 recusas na janela -> 4008")


def test_lote_de_1_mb_passa_e_a_repeticao_devolve_as_sequencias(cliente, gateway, sessao) -> None:
    m = _aprovado(cliente)
    with conectado(cliente, m) as a:
        machine_id = sessao.execute(text("SELECT machine_id FROM agents WHERE id = :a"), {"a": m.agent_id}).scalar_one()
        _, version_id = automacao(sessao)
        _, job_id = execucao(sessao, version_id, datetime.now(UTC))
        attempt_id = tentativa_agente(sessao, job_id, Agente(m.agent_id, a.instancia, machine_id))

        eventos = [{"event_id": f"evt_{n}", "event_sequence": n, "event_type": "log", "level": "INFO",
                    "occurred_at": _agora_texto(), "payload": {"message": "x" * 60_000}} for n in range(1, 17)]
        lote = a.envelope("execution.event.batch", {"execution_attempt_id": attempt_id, "events": eventos})
        tamanho = len(json.dumps(lote, separators=(",", ":")).encode())
        assert 960_000 < tamanho < 1_000_000, tamanho
        a.ws.send_text(json.dumps(lote, separators=(",", ":")))
        ack = a.resposta(lote)
        assert ack["message_type"] == "portal.ack", ack
        resultado = ack["payload"]["result"]
        assert resultado["accepted_events"] == 16 and resultado["acknowledgement"]["highest_contiguous_sequence"] == 16

        a.ws.send_text(json.dumps({**lote, "sent_at": _agora_texto()}, separators=(",", ":")))
        repetido = a.resposta(lote)
        assert repetido["payload"]["duplicate"] is True
        assert repetido["payload"]["result"]["acknowledgement"]["highest_contiguous_sequence"] == 16
        assert repetido["payload"]["result"]["accepted_events"] == 0

        grande = a.envelope("execution.event.batch", {"execution_attempt_id": attempt_id, "events": [
            {**e, "event_sequence": e["event_sequence"] + 100, "event_id": f"evt_g{e['event_sequence']}",
             "payload": {"message": "y" * 63_000}} for e in eventos]})
        assert 1_000_000 < len(json.dumps(grande).encode()) < 1_048_576
        a.ws.send_text(json.dumps(grande))
        assert a.resposta(grande)["payload"]["code"] == "MESSAGE_TOO_LARGE"
        assert a.resposta(a.enviar("agent.heartbeat", _heartbeat()))["message_type"] == "portal.ack"
    assert sessao.execute(text("SELECT count(*) FROM execution_events WHERE execution_attempt_id = :a"),
                          {"a": attempt_id}).scalar_one() == 16
    print(f"\nlote de {tamanho} bytes aceito (16 eventos); repetido devolve as sequências; acima de 1 000 000:"
          " MESSAGE_TOO_LARGE sem cair")


# --------------------------------------------------------------------------- comandos


def test_comando_reenviado_com_espera_crescente_ate_o_ack(cliente, gateway, sessao, monkeypatch) -> None:
    from modules.fleet.domain import comandos

    monkeypatch.setattr(comandos, "ESPERAS_DE_REENVIO_S", (0.6, 1.2, 2.4, 4.8, 9.6))
    monkeypatch.setattr(comandos, "VARIACAO_DO_REENVIO", 0.0)
    with conectado(cliente) as a:
        pedido = cliente.post(f"/api/v1/agents/{a.m.agent_id}/capabilities/refresh")
        assert pedido.status_code == 200, pedido.text
        command_id = pedido.json()["command"]["id"]
        chegadas = []
        for tentativa in (1, 2, 3):
            corpo = a.mensagem()
            assert corpo["message_type"] == "agent.capabilities.request", corpo
            chegadas.append(time.monotonic())
            assert corpo["message_id"] == f"msg_{command_id}" and corpo["command"]["attempt"] == tentativa
            assert corpo["correlation_id"] == command_id and "causation_id" not in corpo
        assert chegadas[1] - chegadas[0] >= 0.5 and chegadas[2] - chegadas[1] >= 1.1, chegadas

        ack = a.enviar("agent.command.ack", {"command_id": command_id, "command_sequence": corpo["command"]["command_sequence"],
                                             "status": "received"})
        assert a.resposta(ack)["payload"]["result"] == {"command_id": command_id, "status": "acknowledged"}
        a.nada_chega(3.0)
        feito = a.enviar("agent.command.ack", {"command_id": command_id, "command_sequence": corpo["command"]["command_sequence"],
                                               "status": "completed"})
        assert a.resposta(feito)["message_type"] == "portal.ack"
    sessao.expire_all()
    linha = sessao.execute(text("SELECT status, attempts, expires_at FROM agent_commands WHERE id = :c"), {"c": command_id}).one()
    assert linha[0] == "acknowledged" and linha[1] == 3 and linha[2] is not None
    print("\ncomando: mesmo message_id nas 3 entregas, attempt 1-2-3 com espera crescente; ack para o reenvio")


def test_fila_de_comandos_no_banco(sessao) -> None:
    from modules.fleet.infrastructure.repositories import SqlAlchemyAgentCommandRepository

    ag = agente(sessao, maquina(sessao))
    repo = SqlAlchemyAgentCommandRepository(sessao)
    with pytest.raises(ValueError):
        repo.create(ag.agent_id, "execution.offer", {"execution_offer_id": "off_x"})
    oferta = repo.create(ag.agent_id, "execution.offer", {"execution_offer_id": "off_x"}, agent_instance_id=ag.instance_id)
    capacidades = repo.create(ag.agent_id, "agent.capabilities.request", {})
    assert oferta.expires_at is not None and capacidades.expires_at is not None  # validade padrão do tipo
    vencido = repo.create(ag.agent_id, "agent.diagnostic.request", {}, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    sessao.commit()

    agora = datetime.now(UTC)
    assert repo.expire_overdue(agora, agent_id=ag.agent_id) == 1
    outra = repo.claim_for_delivery(ag.agent_id, "agi_outra_instancia", 50, agora, retry_delay=lambda n: 5 * n)
    assert [c.id for c in outra] == [capacidades.id]  # a oferta é só da instância dela
    da_oferta = repo.claim_for_delivery(ag.agent_id, ag.instance_id, 50, agora, retry_delay=lambda n: 5 * n)
    assert [c.id for c in da_oferta] == [oferta.id]
    assert repo.claim_for_delivery(ag.agent_id, ag.instance_id, 50, agora + timedelta(seconds=4)) == []
    de_novo = repo.claim_for_delivery(ag.agent_id, ag.instance_id, 50, agora + timedelta(seconds=6), retry_delay=lambda n: 5 * n)
    assert {c.id: c.attempts for c in de_novo} == {oferta.id: 2, capacidades.id: 2}
    proxima = repo.next_due_at(ag.agent_id, ag.instance_id, agora)
    assert proxima == agora + timedelta(seconds=16)
    assert repo.acknowledge(ag.agent_id, capacidades.id, capacidades.command_sequence + 1, "received", agora) is None
    assert repo.acknowledge(ag.agent_id, capacidades.id, capacidades.command_sequence, "rejected", agora,
                            reason_code="UNKNOWN_ACTION").status == "failed"
    assert repo.acknowledge(ag.agent_id, capacidades.id, capacidades.command_sequence, "received", agora).status == "failed"
    sessao.commit()
    estados = dict(sessao.execute(text("SELECT id, status FROM agent_commands WHERE agent_id = :a"), {"a": ag.agent_id}).all())
    assert estados == {oferta.id: "sent", capacidades.id: "failed", vencido.id: "expired"}
    print("\nfila: validade padrão, vencido não sai, oferta só para a instância dela, reenvio adiado, ack não reabre")


def test_configuracao_substitui_a_pendente_e_diagnostico_sem_payload_livre(cliente, sessao) -> None:
    m = _aprovado(cliente)
    primeira = cliente.patch(f"/api/v1/agents/{m.agent_id}", json={"configuration": {"heartbeat_interval_seconds": 20}})
    segunda = cliente.patch(f"/api/v1/agents/{m.agent_id}", json={"configuration": {"stale_after_seconds": 70}})
    assert primeira.status_code == segunda.status_code == 200, (primeira.text, segunda.text)
    c1, c2 = primeira.json()["command"], segunda.json()["command"]
    assert (c1["payload"]["revision"], c2["payload"]["revision"]) == (1, 2)
    assert c2["supersedes"] == c1["id"] and c2["payload"]["configuration"]["heartbeat_interval_seconds"] == 20
    sessao.expire_all()
    assert tuple(sessao.execute(text("SELECT status, last_error FROM agent_commands WHERE id = :c"), {"c": c1["id"]}).one()) == (
        "cancelled", f"superseded:{c2['id']}")
    assert cliente.patch(f"/api/v1/agents/{m.agent_id}", json={"configuration": {"heartbeat_interval_seconds": 1}}).status_code == 422
    assert cliente.patch(f"/api/v1/agents/{m.agent_id}", json={"desired_version": "a última"}).status_code == 422
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/update", json={"desired_version": "ultima"}).status_code == 422

    livre = cliente.post(f"/api/v1/agents/{m.agent_id}/diagnostics", json={"payload": {"script": "Remove-Item C:\\"}})
    assert livre.status_code == 200 and livre.json()["command"]["payload"] == {}
    com_motivo = cliente.post(f"/api/v1/agents/{m.agent_id}/diagnostics", json={"reason": "Agent lento"})
    assert com_motivo.json()["command"]["payload"] == {"reason": "Agent lento"}
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/diagnostics", json={"reason": "x" * 201}).status_code == 422
    print("\nconfiguração: revisão 1 e 2, a nova substitui a pendente; diagnóstico ignora payload livre (regra S3)")


def test_resposta_do_diagnostico_e_inbox(cliente, sessao) -> None:
    from gateway.agent_gateway.errors import GatewayError
    from gateway.agent_gateway.message_router import route_agent_message

    m = _aprovado(cliente)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    sessao.execute(text("INSERT INTO agent_instances (id, agent_id, process_started_at) VALUES (:i, :a, now())"),
                   {"i": instancia, "a": m.agent_id})
    sessao.commit()
    command_id = cliente.post(f"/api/v1/agents/{m.agent_id}/diagnostics", json={}).json()["command"]["id"]

    def envelope(message_type: str, payload: dict[str, Any], message_id: str | None = None, agent_id: str | None = None) -> dict[str, Any]:
        corpo = {"protocol_version": "1.0", "message_id": message_id or f"msg_{uuid.uuid4().hex}", "message_type": message_type,
                 "sent_at": _agora_texto(), "agent_id": agent_id or m.agent_id, "agent_instance_id": instancia, "payload": payload}
        assert validate_message(corpo, AGENT_TO_PORTAL) is None
        return corpo

    resultado = {"command_id": command_id, "status": "failed", "summary": "sem disco",
                 "error": {"code": "DISK_FULL", "message": "Disco cheio"}}
    primeira = envelope("agent.diagnostic.result", resultado)
    assert route_agent_message(sessao, primeira).duplicate is False
    assert route_agent_message(sessao, {**primeira, "sent_at": _agora_texto()}).duplicate is True
    route_agent_message(sessao, envelope("agent.diagnostic.result", resultado))  # outro message_id: idempotente
    linhas = sessao.execute(text("SELECT status, error FROM agent_diagnostics WHERE request_command_id = :c"), {"c": command_id}).all()
    assert [tuple(linha) for linha in linhas] == [("failed", "DISK_FULL: Disco cheio")]

    with pytest.raises(GatewayError) as recusa:
        route_agent_message(sessao, envelope("agent.diagnostic.result", {"command_id": "cmd_outro", "status": "completed"}))
    assert recusa.value.code == "NOT_FOUND"
    with pytest.raises(GatewayError) as recusa:
        route_agent_message(sessao, {**primeira, "payload": {**resultado, "summary": "outro"}})
    assert recusa.value.code == "MESSAGE_ID_CONFLICT"

    # Linha que ficou só "recebida" (o processamento caiu no meio) é processada de novo.
    from modules.telemetry.infrastructure.repositories.sqlalchemy_inbox import message_hash

    progresso = envelope("agent.update.progress", {"status": "downloading", "progress": 10})
    sessao.execute(text("INSERT INTO inbox_messages (message_id, source, source_id, message_type, payload_hash, status, payload,"
                        " attempts) VALUES (:i, 'agent', :a, 'agent.update.progress', :h, 'received', CAST(:p AS jsonb), 1)"),
                   {"i": progresso["message_id"], "a": m.agent_id, "h": message_hash("agent.update.progress", progresso["payload"]),
                    "p": json.dumps(progresso)})
    sessao.commit()
    refeita = route_agent_message(sessao, progresso)
    assert refeita.duplicate is False and refeita.result == {"status": "downloading"}
    assert sessao.execute(text("SELECT status, attempts FROM inbox_messages WHERE message_id = :i"),
                          {"i": progresso["message_id"]}).one() == ("processed", 2)
    print("\ninbox: repetição processada = duplicate; recebida e não processada = processa de novo; conflito de conteúdo")


def test_conexao_substituida_nao_deixa_o_agent_desconectado(cliente, gateway, sessao) -> None:
    m = _aprovado(cliente)
    primeira = conectado(cliente, m)
    a = primeira.__enter__()
    try:
        with conectado(cliente, m) as b:
            antes, codigo = a.fechamento()
            assert [r["message_type"] for r in antes] == ["portal.disconnect"] and codigo == 4000
            assert antes[0]["payload"] == {"reason": "replaced_by_new_connection"}
            primeira.__exit__(None, None, None)  # a antiga termina (e registra a queda) com a nova aberta
            primeira = None
            sessao.expire_all()
            assert sessao.execute(text("SELECT connectivity_status FROM agents WHERE id = :a"),
                                  {"a": m.agent_id}).scalar_one() == "online"
            estados = dict(sessao.execute(text("SELECT agent_instance_id, status FROM agent_connections WHERE agent_id = :a"),
                                          {"a": m.agent_id}).all())
            assert estados == {a.instancia: "closed", b.instancia: "open"}
            assert b.resposta(b.enviar("agent.heartbeat", _heartbeat()))["message_type"] == "portal.ack"
    finally:
        if primeira is not None:
            primeira.__exit__(None, None, None)
    sessao.expire_all()
    assert sessao.execute(text("SELECT connectivity_status FROM agents WHERE id = :a"), {"a": m.agent_id}).scalar_one() == "disconnected"
    print("\nsubstituída: a antiga recebe replaced_by_new_connection e 4000; o Agent segue online até a nova cair")


def test_comando_novo_chega_na_hora_e_nao_na_volta_de_2_s(cliente, gateway) -> None:
    """ADR-089: o aviso do commit acorda a entrega; antes, o comando esperava até 2 s pela volta seguinte."""
    with conectado(cliente) as a:
        a.nada_chega(2.5)  # o que vem logo ao conectar já saiu; o laço está esperando
        tempos = []
        for _ in range(3):
            inicio = time.monotonic()
            pedido = cliente.post(f"/api/v1/agents/{a.m.agent_id}/capabilities/refresh")
            assert pedido.status_code == 200, pedido.text
            corpo = a.mensagem()
            assert corpo["message_type"] == "agent.capabilities.request", corpo
            tempos.append(time.monotonic() - inicio)
            a.enviar("agent.command.ack", {"command_id": corpo["command"]["command_id"],
                                           "command_sequence": corpo["command"]["command_sequence"], "status": "completed"})
            a.mensagem()  # o portal.ack
            time.sleep(0.7)
        assert max(tempos) < 0.6, tempos
