"""Toda mensagem que o Portal manda ao Agent, gerada pelos produtores reais, segue ``contracts/``.

Sem banco: os casos de uso rodam com repositórios falsos e o envelope sai pelas mesmas funções do
gateway (``portal_envelope``, ``portal_ack``, ``portal_error``, ``portal_disconnect``,
``build_command_envelope``). Também confere que o que o gateway aceita e os limites que ele aplica são
os do contrato.

Oferta, commit, cancelamento e o ``portal.ack`` do ``artifact.created`` saem pelos produtores
reescritos no Pacote D; nenhuma saída fica fora da conferência (``OUTBOUND_IN_TRANSITION`` vazio).
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from gateway.agent_gateway.command_delivery import build_command_envelope
from gateway.agent_gateway.errors import GatewayError, portal_error_codes
from gateway.agent_gateway.limits import load_gateway_limits
from gateway.agent_gateway.message_router import SUPPORTED_AGENT_MESSAGES, _lease_result
from gateway.agent_gateway.outbound import (
    OUTBOUND_IN_TRANSITION,
    OutboundInvalid,
    check_outbound,
    json_safe,
    portal_ack,
    portal_disconnect,
    portal_envelope,
    portal_error,
)
from gateway.agent_gateway.protocol_negotiation import MINIMUM_PROTOCOL_VERSION
from modules.fleet.application.dto import ActorDTO, AgentCommandDTO, AgentDTO, AgentDiagnosticDTO
from modules.fleet.application.use_cases import (
    RecordAgentConnected,
    RequestAgentCapabilitiesRefresh,
    RequestAgentDiagnostic,
    RequestAgentUpdate,
    UpdateAgentConfiguration,
)
from modules.fleet.application.use_cases._shared import default_configuration
from modules.fleet.application.use_cases.cadastro_agent import Corte
from modules.fleet.domain.errors import MessageValidationError
from modules.shared.infrastructure.contracts import (
    AGENT_TO_PORTAL,
    CONTRACTS_ROOT,
    PORTAL_TO_AGENT,
    ContractViolation,
    catalog,
    limits,
    validate_document,
    validate_message,
)

AGENT = "agt_saida0000000000000001"
INSTANCIA = "agi_saida0000000000000001"
AGORA = datetime(2026, 11, 27, 13, 0, tzinfo=UTC)
ATOR = ActorDTO("user", "1")


def _conforme(envelope: dict[str, Any]) -> None:
    json.dumps(envelope)  # vai pelo WebSocket como JSON
    erro = validate_message(envelope, PORTAL_TO_AGENT)
    assert erro is None, f"{envelope['message_type']}: {erro.code} em {erro.path}: {erro.message}"


# --------------------------------------------------------------------------- repositórios falsos


class _Agents:
    def __init__(self) -> None:
        self.agent = AgentDTO(
            id=AGENT, name="MAQ-SAIDA", hostname="maq-saida", enabled=True, connectivity_status="offline",
            administrative_status="enabled", health_status="healthy", occupancy_status="idle",
            current_version="0.1.0", desired_version=None, protocol_version="1.0", created_at=AGORA,
            updated_at=AGORA, last_seen_at=None, disabled_at=None)

    def get(self, agent_id: str) -> AgentDTO | None:
        return self.agent if agent_id == AGENT else None

    def save(self, agent: AgentDTO) -> AgentDTO:
        self.agent = agent
        return agent


class _Instances:
    def __init__(self) -> None:
        self.items: dict[str, Any] = {}

    def get(self, instance_id: str):
        return self.items.get(instance_id)

    def add(self, instance):
        self.items[instance.id] = instance
        return instance

    def save(self, instance):
        self.items[instance.id] = instance
        return instance


class _Connections:
    def close_active_for_agent(self, *args: Any) -> None:
        pass

    def open(self, *args: Any) -> None:
        pass


class _Configurations:
    def __init__(self, **mudar: Any) -> None:
        self.config = replace(default_configuration(AGENT), **mudar)

    def get(self, agent_id: str):
        return self.config if agent_id == AGENT else None

    def save(self, config):
        self.config = config
        return config


class _Commands:
    """Fila de comandos em memória com a mesma regra de substituição do repositório de verdade."""

    def __init__(self) -> None:
        self.items: list[AgentCommandDTO] = []

    def create(self, agent_id: str, message_type: str, payload: dict[str, Any], expires_at: datetime | None = None,
               agent_instance_id: str | None = None, *, supersede_pending: bool = False) -> AgentCommandDTO:
        tipo = catalog().message_types[message_type]
        anteriores = [c for c in self.items if c.message_type == message_type and c.status in ("pending", "sent")]
        command = AgentCommandDTO(
            id=f"cmd_{len(self.items) + 1:032x}", agent_id=agent_id, agent_instance_id=agent_instance_id,
            command_sequence=len(self.items) + 1, message_type=message_type, payload=payload, status="pending",
            created_at=AGORA, available_at=AGORA,
            expires_at=expires_at or AGORA + timedelta(seconds=tipo.default_validity_seconds), attempts=1,
            supersedes=anteriores[-1].id if supersede_pending and anteriores else None)
        if supersede_pending:
            self.items = [replace(c, status="cancelled") if c in anteriores else c for c in self.items]
        self.items.append(command)
        return command


class _Diagnostics:
    def add(self, diagnostic: AgentDiagnosticDTO) -> AgentDiagnosticDTO:
        return diagnostic


class _Transaction:
    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def _comando(command: AgentCommandDTO) -> dict[str, Any]:
    return build_command_envelope(AGENT, INSTANCIA, "1.0", command)


# --------------------------------------------------------------------------- controle


@pytest.mark.parametrize("desejada", [None, "1.2.0"])
def test_agent_connected_do_caso_de_uso(desejada: str | None) -> None:
    _, payload = RecordAgentConnected(
        _Agents(), _Instances(), _Connections(), _Configurations(desired_version=desejada), None, None, _Transaction(),
    ).execute(AGENT, INSTANCIA, "conn_1", "1.0", "0.1.0", minimum_protocol_version=MINIMUM_PROTOCOL_VERSION,
              limits=load_gateway_limits().websocket_block(), process_started_at="2026-11-27T12:59:00Z")
    envelope = portal_envelope("agent.connected", payload, agent_id=AGENT, agent_instance_id=INSTANCIA,
                               correlation_id="msg_connect_0001")
    _conforme(envelope)
    assert payload["limits"] == limits()["websocket"]
    assert payload["portal_time"].endswith("Z") and payload["desired_agent_version"] == desejada
    assert "causation_id" not in envelope


@pytest.mark.parametrize("tipo", sorted(t.name for t in catalog().message_types.values() if t.direction == AGENT_TO_PORTAL
                                        and t.name not in {"agent.connect", "execution.event.batch",
                                                           "artifact.created", "execution.lease.renew"}))
def test_portal_ack_de_cada_tipo(tipo: str) -> None:
    for duplicate in (False, True):
        _conforme(portal_ack(AGENT, INSTANCIA, "msg_do_agent_0001", tipo, duplicate=duplicate,
                             result=json_safe({"ok": True, "quando": AGORA})))
    _conforme(portal_ack(AGENT, INSTANCIA, "msg_do_agent_0001", tipo, duplicate=True))


def test_portal_ack_do_lote_de_eventos_leva_as_sequencias() -> None:
    from modules.telemetry.application.dto import EventAcknowledgementDTO, EventBatchAckDTO, to_payload
    from modules.telemetry.application.use_cases.events import _compute_ack

    ack = EventBatchAckDTO(message_type="execution.event.ack", execution_attempt_id="att_1", accepted_events=2,
                           duplicate_events=1, acknowledgement=_compute_ack("att_1", [1, 2, 4], [2]))
    assert isinstance(ack.acknowledgement, EventAcknowledgementDTO)
    resultado = json_safe(to_payload(ack))
    for duplicate in (False, True):
        _conforme(portal_ack(AGENT, INSTANCIA, "msg_lote_0001", "execution.event.batch", duplicate=duplicate, result=resultado))


def test_portal_ack_da_renovacao_do_lease() -> None:
    from modules.dispatch.application.dto import ExecutionLeaseDTO

    lease = ExecutionLeaseDTO(id="lea_1", execution_attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA,
                              status="active", issued_at=AGORA, expires_at=AGORA + timedelta(minutes=10),
                              last_renewed_at=AGORA, renewal_sequence=3, grace_until=AGORA + timedelta(minutes=11))
    _conforme(portal_ack(AGENT, INSTANCIA, "msg_lease_0001", "execution.lease.renew", duplicate=False,
                         result=_lease_result(lease)))


@pytest.mark.parametrize("code", sorted(portal_error_codes()))
def test_portal_error_de_cada_codigo(code: str) -> None:
    erro = GatewayError("motivo", code=code, path="/payload/campo",
                        retry_after_ms=1500 if code == "RATE_LIMITED" else None)
    envelope = portal_error(AGENT, INSTANCIA, erro.code, erro.message, correlation_id="msg_recusada_0001",
                            path=erro.path, retry_after_ms=erro.retry_after_ms)
    _conforme(envelope)
    assert envelope["payload"] == erro.payload()
    # Sem correlação (a mensagem recusada nem era JSON): o campo não vai.
    _conforme(portal_error(AGENT, INSTANCIA, erro.code, "x" * 900, retry_after_ms=erro.retry_after_ms))


def test_portal_error_codigos_e_fechamentos_vem_do_contrato() -> None:
    contrato = json.loads((CONTRACTS_ROOT / "errors" / "portal-error-codes.json").read_text(encoding="utf-8"))
    fechamentos = json.loads((CONTRACTS_ROOT / "protocol" / "v1" / "close-codes.json").read_text(encoding="utf-8"))
    assert set(portal_error_codes()) == set(contrato["enum"])
    for code, regra in portal_error_codes().items():
        assert regra.fatal == contrato["x-codigos"][code]["fatal"]
        assert regra.fatal == (regra.close_code is not None), code
        if regra.close_code is not None:
            assert str(regra.close_code) in fechamentos["codigos"], code
    with pytest.raises(ValueError):
        GatewayError("x", code="MISSING_MESSAGE_ID")


def test_portal_disconnect_de_cada_motivo() -> None:
    schema = json.loads((CONTRACTS_ROOT / "messages" / "portal-to-agent" / "portal-disconnect.schema.json").read_text(encoding="utf-8"))
    for reason in schema["properties"]["reason"]["enum"]:
        _conforme(portal_disconnect(AGENT, INSTANCIA, reason))
    _conforme(portal_disconnect(AGENT, INSTANCIA, "server_shutdown", reconnect_after_seconds=30))
    # Os cortes da vigia da identidade (Pacote B) são motivos do contrato.
    for corte in (Corte("revoked", 4001), Corte("quarantined", 4001), Corte("disabled", 4001), Corte("session_expired", 4010)):
        _conforme(portal_disconnect(AGENT, INSTANCIA, corte.motivo))


# --------------------------------------------------------------------------- comandos


def test_configuracao_nova_leva_revisao_e_substitui_a_pendente() -> None:
    commands = _Commands()
    caso = UpdateAgentConfiguration(_Agents(), _Configurations(), commands, None, None, _Transaction(),
                                    conferir=validate_document)
    primeira = caso.execute(AGENT, ATOR, {"heartbeat_interval_seconds": 20})["command"]
    segunda = caso.execute(AGENT, ATOR, {"administrator_pool_limits": {"interactive": 1, "browser": None, "background": 3}})["command"]
    for command in (primeira, segunda):
        _conforme(_comando(command))
    assert primeira.payload["revision"] == 1 and segunda.payload["revision"] == 2
    assert segunda.supersedes == primeira.id and _comando(segunda)["command"]["supersedes"] == primeira.id
    assert segunda.payload["configuration"]["administrator_pool_limits"] == {"interactive": 1, "background": 3}
    assert commands.items[0].status == "cancelled"
    with pytest.raises(MessageValidationError, match="heartbeat_interval_seconds"):
        caso.execute(AGENT, ATOR, {"heartbeat_interval_seconds": 1})
    with pytest.raises(MessageValidationError, match="desired_version"):
        caso.execute(AGENT, ATOR, {"desired_version": "latest"})


def test_diagnostico_capacidades_e_atualizacao() -> None:
    commands = _Commands()
    diagnostico = RequestAgentDiagnostic(_Agents(), commands, _Diagnostics(), None, None, _Transaction())
    _conforme(_comando(diagnostico.execute(AGENT, ATOR)["command"]))
    com_motivo = diagnostico.execute(AGENT, ATOR, "Agent lento")["command"]
    _conforme(_comando(com_motivo))
    assert com_motivo.payload == {"reason": "Agent lento"}
    with pytest.raises(MessageValidationError):
        diagnostico.execute(AGENT, ATOR, "x" * 201)

    capacidades = RequestAgentCapabilitiesRefresh(_Agents(), commands, None, None, _Transaction()).execute(AGENT, ATOR)
    _conforme(_comando(capacidades["command"]))

    atualizar = RequestAgentUpdate(_Agents(), commands, None, None, _Transaction(), conferir=validate_document)
    _conforme(_comando(atualizar.execute(AGENT, ATOR, "1.6.0")["command"]))
    with pytest.raises(MessageValidationError):
        atualizar.execute(AGENT, ATOR, "ultima")


def test_envelope_do_comando_e_estavel_entre_reenvios() -> None:
    command = _Commands().create(AGENT, "agent.capabilities.request", {})
    primeira = build_command_envelope(AGENT, INSTANCIA, "1.0", replace(command, attempts=1), sent_at=AGORA)
    terceira = build_command_envelope(AGENT, INSTANCIA, "1.0", replace(command, attempts=3), sent_at=AGORA + timedelta(seconds=40))
    assert primeira["message_id"] == terceira["message_id"] == f"msg_{command.id}"
    assert primeira["correlation_id"] == command.id
    assert (primeira["command"]["attempt"], terceira["command"]["attempt"]) == (1, 3)
    assert primeira["command"]["command_id"] == command.id and "command_id" not in primeira["payload"]
    assert "causation_id" not in primeira and primeira["sent_at"].endswith("Z")
    assert primeira["command"]["expires_at"].endswith("Z")
    for envelope in (primeira, terceira):
        _conforme(envelope)


def test_saida_fora_do_contrato_nao_sai(monkeypatch: pytest.MonkeyPatch) -> None:
    command = _Commands().create(AGENT, "agent.capabilities.request", {"livre": "não pode"})
    envelope = _comando(command)
    with pytest.raises(ContractViolation):  # nos testes (PORTAL_GATEWAY_SAIDA_ESTRITA=1)
        check_outbound(envelope)
    monkeypatch.setenv("PORTAL_GATEWAY_SAIDA_ESTRITA", "0")
    with pytest.raises(OutboundInvalid):  # em produção: quem chamou marca failed e não envia
        check_outbound(envelope)


# --------------------------------------------------------------------------- caminho de execução (Pacote D)


def _oferta_e_tentativa(status: str):
    from modules.orchestration.application.dto import ExecutionAttemptDTO, ExecutionOfferDTO

    agora = datetime.now(UTC)  # o commit confere a validade da oferta com o relógio de verdade
    offer = ExecutionOfferDTO(id="off_1", execution_attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA,
                              status=status, requirements_snapshot={"execution_id": "exe_1", "timeout_policy": {}},
                              offered_at=agora, expires_at=agora + timedelta(seconds=60), accepted_at=agora)
    attempt = ExecutionAttemptDTO(id="att_1", task_execution_id="tsk_1", attempt_number=1, agent_id=AGENT,
                                  agent_instance_id=INSTANCIA, status=status, runtime_version_id=None, package_id="pkg_1",
                                  offer_id="off_1", created_at=agora, offered_at=agora, accepted_at=agora)
    return offer, attempt


@pytest.mark.parametrize("modo,travas,capacidades", [
    ("background", [], []),
    ("interactive", ["recurso.exclusivo", {"key": "machine:mch_1:screen", "scope": "maquina_tela"}],
     [{"key": "agent.background_execution"}, "browser.chromium"]),
])
def test_oferta_do_scheduler(modo: str, travas: list[Any], capacidades: list[Any]) -> None:
    from modules.dispatch.application.use_cases.scheduler import _execution_offer_payload
    from modules.orchestration.application.dto import TaskExecutionDTO

    offer, _ = _oferta_e_tentativa("offered")
    task = TaskExecutionDTO(id="tsk_1", execution_id="exe_1", automation_version_id=42, status="queued", priority=0,
                            parameters={"competencia": "11/2026"}, result=None, retry_policy={}, timeout_policy={},
                            created_at=AGORA, input={"itens": ["5081", "100"], "dados_dos_itens": [
                                {"chave": "5081", "rotulo": "Empresa 5081"}, {"chave": "100", "rotulo": "Empresa 100"}]})
    requirements = {
        "automation_id": 10, "automation_key": "certification.echo", "automation_name": "Eco",
        "automation_version": "1.0.0", "execution_mode": modo, "runtime": {"id": "python-core", "version": "3.13"},
        "package": {"id": "pkg_1", "sha256": "a" * 64, "size_bytes": 123}, "exclusive_resources": travas,
        "required_capabilities": capacidades, "timeout_policy": {"lease_duration_seconds": 600, "graceful_cancel_seconds": 30,
                                                                  "execution_timeout_seconds": 3600},
    }
    command = _Commands().create(AGENT, "execution.offer", _execution_offer_payload(offer, task, requirements),
                                 agent_instance_id=INSTANCIA)
    oferta = _comando(command)
    _conforme(oferta)
    payload = oferta["payload"]
    assert payload["input_summary"] == {"itens": 2} and payload["execution_mode"] == modo
    assert payload["package"] == {"id": "pkg_1", "sha256": "a" * 64, "size_bytes": 123}
    assert payload["timeouts"] == {"lease_duration_seconds": 600, "graceful_cancel_seconds": 30, "max_duration_seconds": 3600}
    assert "agent_id" not in payload and "input" not in payload and "download_url" not in json.dumps(payload)


def test_commit_da_oferta() -> None:
    from modules.dispatch.application.use_cases.offers import CommitExecutionOffer
    from modules.orchestration.application.dto import TaskExecutionDTO

    offer, attempt = _oferta_e_tentativa("accepted")
    commands = _Commands()
    task = TaskExecutionDTO(id="tsk_1", execution_id="exe_1", automation_version_id=42, status="queued", priority=0,
                            parameters={}, input={}, result=None, retry_policy={}, timeout_policy={}, created_at=AGORA)

    class _Tasks:
        def get(self, _id):
            return task

    class _Offers:
        def get(self, _id):
            return offer

        def save(self, dto, commit_token_hash=None):
            return dto

    class _Attempts:
        def get(self, _id):
            return attempt

        def save(self, dto):
            return dto

    class _Leases:
        def active_for_attempt(self, _id):
            return None

        def add(self, dto):
            return dto

    class _Outbox:
        def append_event(self, *args: Any) -> None:
            pass

    CommitExecutionOffer(_Attempts(), _Tasks(), _Offers(), _Leases(), commands, _Outbox(), _Transaction()).execute(
        offer_id="off_1", attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA)
    commit = _comando(commands.items[-1])
    _conforme(commit)
    assert commit["payload"]["execution_id"] == "exe_1" and commit["payload"]["lease_expires_at"].endswith("Z")
    assert "agent_id" not in commit["payload"] and "agent_instance_id" not in commit["payload"]


def test_cancelamento() -> None:
    from modules.orchestration.application.dto import ExecutionDTO, TaskExecutionDTO
    from modules.orchestration.application.use_cases.resilience import RequestExecutionCancellation

    _, attempt = _oferta_e_tentativa("running")
    execution = ExecutionDTO(id="exe_1", type="automation", origin="manual", status="running", requested_by="1",
                             organization_id=None, input={}, result=None, correlation_id=None, idempotency_key=None,
                             created_at=AGORA)
    task = TaskExecutionDTO(id="tsk_1", execution_id="exe_1", automation_version_id=42, status="running", priority=0,
                            parameters={}, input={}, result=None, retry_policy={}, timeout_policy={}, created_at=AGORA)
    commands = _Commands()

    class _Repo:
        def __init__(self, item=None, lista=None):
            self.item, self.lista = item, lista or []

        def get(self, _id):
            return self.item

        def list_for_execution(self, _id):
            return self.lista

        def save(self, dto):
            return dto

        def current_for_execution(self, _id):
            return None

        def add(self, dto):
            return dto

    class _Outbox:
        def append_event(self, *args: Any) -> None:
            pass

    RequestExecutionCancellation(_Repo(execution), _Repo(lista=[task]), _Repo(lista=[attempt]), _Repo(), commands,
                                 _Repo(), _Repo(), _Repo(), _Outbox(), _Transaction()).execute(
        "exe_1", actor=ActorDTO("user", "1"), reason="parada pedida no Portal")
    cancelamento = _comando(commands.items[-1])
    _conforme(cancelamento)
    assert cancelamento["payload"]["mode"] == "agora" and cancelamento["payload"]["force_after"].endswith("Z")


@pytest.mark.parametrize("base", ["https://portal.local", "http://localhost:8000"])
def test_portal_ack_do_artefato_criado(base: str) -> None:
    """O ack do ``artifact.created`` sai do caso de uso real: a URL é a rota de upload do Agent, relativa ao
    Portal (vale com qualquer endereço público, inclusive ``http`` em desenvolvimento)."""
    from modules.storage.application.dto import InitiateArtifactUploadCommand, to_payload
    from modules.storage.application.use_cases import InitiateArtifactUpload
    from modules.storage.infrastructure.adapters import ApiArtifactTemporaryUrlProvider
    from modules.telemetry.application.dto import AttemptTelemetryContextDTO

    class _Itens:
        def __init__(self) -> None:
            self.itens: dict[str, Any] = {}

        def add(self, item):
            self.itens[item.id] = item
            return item

        def get(self, item_id):
            return self.itens.get(item_id)

        def update(self, item):
            return self.add(item)

    class _Tentativas:
        def get_context(self, _id):
            return AttemptTelemetryContextDTO(
                execution_id="exe_1", task_execution_id="tsk_1", execution_attempt_id="att_1", agent_id=AGENT,
                agent_instance_id=INSTANCIA, attempt_status="running", task_status="running", execution_status="running")

    class _Armazenamento:
        provider_name = "package_storage"

    sessoes = _Itens()
    resultado = InitiateArtifactUpload(_Itens(), _Itens(), _Itens(), sessoes, _Tentativas(), _Armazenamento(),
                                       ApiArtifactTemporaryUrlProvider(base, "/api/v1"), _Transaction()).execute(
        InitiateArtifactUploadCommand(execution_attempt_id="att_1", name="passos/img_1.jpg", content_type="image/jpeg",
                                      size_bytes=10, sha256="c" * 64, agent_id=AGENT, agent_instance_id=INSTANCIA,
                                      created_by=AGENT))
    ack = portal_ack(AGENT, INSTANCIA, "msg_artefato_0001", "artifact.created", duplicate=False,
                     result=json_safe(to_payload(resultado)))
    _conforme(ack)
    assert ack["payload"]["result"]["upload_url"] == f"/api/v1/agent-gateway/uploads/{resultado.upload_session_id}"
    sessao = sessoes.get(resultado.upload_session_id)
    assert (sessao.opened_by_type, sessao.agent_id, sessao.agent_instance_id) == ("agent", AGENT, INSTANCIA)


def test_nenhuma_saida_em_transicao() -> None:
    assert OUTBOUND_IN_TRANSITION == frozenset()


# --------------------------------------------------------------------------- o gateway e o contrato


def test_o_gateway_aceita_exatamente_os_tipos_do_agent_no_contrato() -> None:
    do_contrato = {t.name for t in catalog().message_types.values() if t.direction == AGENT_TO_PORTAL}
    assert SUPPORTED_AGENT_MESSAGES == do_contrato


def test_os_limites_do_gateway_sao_os_do_contrato() -> None:
    gateway = load_gateway_limits()
    assert gateway.websocket_block() == limits()["websocket"]
    assert gateway.message_limit("execution.event.batch") == catalog().message_byte_limit("execution.event.batch")
    assert gateway.message_limit("agent.profile.updated") == catalog().message_byte_limit("agent.profile.updated") == 262_144
    assert gateway.message_limit("agent.desired_state.status") == limits()["websocket"]["max_message_bytes"]
    assert gateway.max_frame_bytes == 1_048_576
