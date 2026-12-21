"""Roteia cada mensagem do Agent (já conferida contra o contrato pelo endpoint) para o caso de uso.

- O inbox guarda cada ``message_id`` uma vez. Repetição de mensagem já processada recebe o mesmo
  ``portal.ack`` com ``duplicate: true`` (e o ``result`` de formato fixo nos tipos que exigem); a que
  ficou só recebida (o processamento caiu no meio) é processada de novo: os casos de uso são
  idempotentes. O mesmo ``message_id`` com outro conteúdo: ``MESSAGE_ID_CONFLICT``.
- Erro de domínio vira ``GatewayError`` com o código do ``portal.error`` (``NOT_FOUND``,
  ``STATE_CONFLICT``, ``PAYLOAD_INVALID``) e a conexão continua. Erro inesperado sobe para o
  endpoint (``GATEWAY_INTERNAL_ERROR``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from gateway.agent_gateway.errors import GatewayError
from gateway.agent_gateway.outbound import json_safe
from modules.dispatch.application.dto import AgentSyncStateCommand, LeaseRenewalCommand
from modules.dispatch.application.use_cases import (
    AcceptExecutionOffer,
    ActivateAttemptDispatchResources,
    CommitExecutionOffer,
    ReconcileAgentSyncState,
    RejectExecutionOffer,
    ReleaseAttemptDispatchResources,
    RenewExecutionLease,
    ScheduleTaskExecution,
)
from modules.dispatch.domain.errors import (
    DispatchError,
    ExecutionAttemptNotFound,
    ExecutionLeaseNotFound,
    ExecutionOfferNotFound,
    OfferSecurityError,
)
from modules.dispatch.infrastructure.adapters import build_dispatch_adapters
from modules.fleet.application.use_cases import (
    AcknowledgeAgentCommand,
    RecordAgentCapabilities,
    RecordAgentCapacity,
    RecordAgentHeartbeat,
    RecordAgentMachineProfile,
)
from modules.fleet.application.use_cases._shared import apply_agent_update, utcnow
from modules.fleet.domain.errors import (
    AgentCommandNotFoundError,
    AgentNotFoundError,
    FleetError,
    MessageValidationError,
)
from modules.fleet.infrastructure.adapters import build_fleet_adapters
from modules.orchestration.application.use_cases import (
    HandleExecutionCancelled,
    HandleExecutionCompleted,
    HandleExecutionFailed,
    HandleExecutionStarted,
    HandleExecutionTimedOut,
)
from modules.orchestration.domain.errors import ExecutionNotFound, ExecutionSecurityError, OrchestrationError
from modules.orchestration.infrastructure.adapters import build_orchestration_adapters
from modules.shared.infrastructure.contracts import ContractViolation
from modules.storage.application.dto import (
    CompleteArtifactUploadCommand,
    FailArtifactUploadCommand,
    InitiateArtifactUploadCommand,
    to_payload as storage_payload,
)
from modules.storage.application.use_cases import CompleteArtifactUpload, FailArtifactUpload, InitiateArtifactUpload
from modules.storage.domain.errors import ArtifactNotFound, ArtifactSecurityError, ArtifactValidationError, StorageError
from modules.storage.infrastructure.adapters import build_storage_adapters
from modules.telemetry.application.dto import EventBatchCommand, to_payload as telemetry_payload
from modules.telemetry.application.use_cases import IngestExecutionEventBatch
from modules.telemetry.domain.errors import (
    ExecutionAttemptTelemetryError,
    TelemetryError,
    TelemetryNotFound,
    TelemetryValidationError,
)
from modules.telemetry.infrastructure.adapters import build_telemetry_adapters
from modules.telemetry.infrastructure.repositories.sqlalchemy_inbox import (
    INBOX_PROCESSED,
    InboxPayloadConflictError,
)

logger = logging.getLogger(__name__)

HANDSHAKE_MESSAGE = "agent.connect"

# Erros de domínio -> código do portal.error (o resto dos erros de domínio é STATE_CONFLICT).
_NOT_FOUND = (
    AgentNotFoundError,
    AgentCommandNotFoundError,
    ExecutionOfferNotFound,
    ExecutionAttemptNotFound,
    ExecutionLeaseNotFound,
    OfferSecurityError,
    ExecutionNotFound,
    ExecutionSecurityError,
    ArtifactNotFound,
    ArtifactSecurityError,
    TelemetryNotFound,
    ExecutionAttemptTelemetryError,
)
_PAYLOAD_INVALID = (TelemetryValidationError, ArtifactValidationError, MessageValidationError)
_DOMAIN_ERRORS = (FleetError, OrchestrationError, DispatchError, TelemetryError, StorageError, ValueError)


@dataclass(frozen=True)
class RouteResult:
    """O que vai no ``portal.ack``: ``result`` (ou ``None``) e se a mensagem já tinha sido processada."""

    result: dict[str, Any] | None
    duplicate: bool


Handler = Callable[[Session, dict[str, Any]], Any]


def route_agent_message(db: Session, envelope: dict[str, Any]) -> RouteResult:
    """Processa uma mensagem do Agent (o envelope já passou pelo contrato e pela identidade)."""
    message_type = envelope["message_type"]
    if message_type == HANDSHAKE_MESSAGE:
        raise GatewayError("agent.connect só vale como primeira mensagem da conexão.", code="STATE_CONFLICT")
    handler = _HANDLERS.get(message_type)
    if handler is None:
        raise GatewayError(f"Tipo {message_type} não é aceito pelo Portal.", code="MESSAGE_TYPE_NOT_SUPPORTED",
                           path="/message_type")

    adapters = build_fleet_adapters(db)
    message_id = envelope["message_id"]
    try:
        situacao = adapters.inbox.record_once(message_id, "agent", envelope["agent_id"], message_type,
                                              envelope["payload"], envelope=envelope)
    except InboxPayloadConflictError as exc:
        db.rollback()
        raise GatewayError(str(exc), code="MESSAGE_ID_CONFLICT", path="/message_id") from exc

    try:
        if situacao == INBOX_PROCESSED:
            result = _repeated_result(db, envelope)
            db.commit()
            return RouteResult(_as_object(result), duplicate=True)
        result = handler(db, envelope)
        adapters.inbox.mark_processed(message_id)
        db.commit()
        return RouteResult(_as_object(result), duplicate=False)
    except GatewayError:
        db.rollback()
        raise
    except ContractViolation:
        db.rollback()
        raise
    except _DOMAIN_ERRORS as exc:
        db.rollback()
        raise domain_error(exc) from exc


def domain_error(exc: Exception) -> GatewayError:
    if isinstance(exc, _NOT_FOUND):
        code = "NOT_FOUND"
    elif isinstance(exc, _PAYLOAD_INVALID):
        code = "PAYLOAD_INVALID"
    else:
        code = "STATE_CONFLICT"
    logger.info("mensagem do Agent recusada (%s): %s", code, exc)
    return GatewayError(str(exc) or exc.__class__.__name__, code=code)


def _repeated_result(db: Session, envelope: dict[str, Any]) -> dict[str, Any] | None:
    """O ``result`` de formato fixo de uma mensagem já processada (os outros tipos não têm)."""
    message_type = envelope["message_type"]
    payload = envelope["payload"]
    if message_type == "execution.cancelled" and payload.get("parada_local"):
        return _resultado_da_parada_local(_tentativa_da_parada_local(db, envelope), payload)
    if message_type == "execution.event.batch":
        return _handle_execution_event_batch(db, envelope)  # idempotente: devolve as sequências
    if message_type == "artifact.created":
        return _handle_artifact_created(db, envelope)
    if message_type == "execution.lease.renew":
        lease = build_dispatch_adapters(db).leases.get(str(payload["lease_id"]))
        if lease is None:
            raise GatewayError("Lease não encontrado.", code="NOT_FOUND")
        return _lease_result(lease)
    return None


def _as_object(result: Any) -> dict[str, Any] | None:
    if result is None:
        return None
    result = json_safe(result)
    return result if isinstance(result, dict) else {"value": result}


# --------------------------------------------------------------------------- Agent


def _agent(envelope: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    return envelope["agent_id"], envelope["agent_instance_id"], envelope["payload"]


def _handle_heartbeat(db: Session, envelope: dict[str, Any]) -> Any:
    agent_id, instance_id, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    return RecordAgentHeartbeat(a.agents, a.instances, a.snapshots, a.interactive_sessions, a.pools, a.configurations,
                                a.outbox, a.transaction).execute(agent_id, instance_id, payload)


def _handle_profile(db: Session, envelope: dict[str, Any]) -> Any:
    """Perfil do Agent e, desde a Fase 3, o último inventário da máquina (a prévia da distribuição lê dele)."""
    from modules.fleet.infrastructure.inventarios import SqlAlchemyInventarios

    agent_id, instance_id, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    return RecordAgentMachineProfile(a.agents, a.profiles, a.outbox, a.transaction,
                                     inventarios=SqlAlchemyInventarios(db)).execute(agent_id, instance_id, payload)


def _handle_capabilities(db: Session, envelope: dict[str, Any]) -> Any:
    agent_id, instance_id, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    return RecordAgentCapabilities(a.agents, a.capabilities, a.outbox, a.transaction).execute(agent_id, instance_id, payload)


def _handle_capacity(db: Session, envelope: dict[str, Any]) -> Any:
    agent_id, instance_id, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    return RecordAgentCapacity(a.agents, a.pools, a.configurations, a.outbox, a.transaction).execute(agent_id, instance_id, payload)


def _handle_command_ack(db: Session, envelope: dict[str, Any]) -> Any:
    agent_id, _, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    return AcknowledgeAgentCommand(a.commands, a.outbox, a.transaction).execute(agent_id, payload)


def _handle_diagnostic_result(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    """Resposta ao ``agent.diagnostic.request``: preenche o diagnóstico pedido (idempotente)."""
    agent_id, instance_id, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    pedido = a.diagnostics.get_for_command(agent_id, str(payload["command_id"]))
    if pedido is None:
        raise AgentCommandNotFoundError("Diagnostic request not found for this Agent.")
    erro = payload.get("error")
    saved = a.diagnostics.save_result(replace(
        pedido,
        agent_instance_id=instance_id,
        status=str(payload["status"]),
        summary=payload.get("summary"),
        details=payload.get("details") or {},
        artifact_id=payload.get("artifact_id"),
        completed_at=pedido.completed_at or utcnow(),
        error=f"{erro['code']}: {erro['message']}" if isinstance(erro, dict) else None,
    ))
    a.outbox.append_event("agent.diagnostic.result", agent_id, {"agent_id": agent_id, "diagnostic_id": saved.id})
    a.transaction.commit()
    return {"diagnostic_id": saved.id, "status": saved.status}


def _handle_update_progress(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, _, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    agent = a.agents.get(agent_id)
    if agent is None:
        raise AgentNotFoundError("Agent not found.")
    status = str(payload["status"])
    current_version = payload.get("current_version") or agent.current_version
    administrative_status = "enabled" if status == "completed" else agent.administrative_status
    a.agents.save(apply_agent_update(agent, current_version=current_version, administrative_status=administrative_status))
    a.outbox.append_event("agent.update.progress", agent_id, {"agent_id": agent_id, "status": status, "progress": payload.get("progress")})
    a.transaction.commit()
    return {"status": status}


def _handle_desired_state_status(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    """Andamento do estado desejado (Fase 4: a versão do Portal Biason). Guarda o que a máquina contou; se ela voltou
    para a versão anterior, pausa aquela versão e o anel volta para a anterior em todas as máquinas. Fase 3: depois do
    commit, o andamento move as linhas da distribuição da máquina e a fila anda (transações próprias)."""
    from modules.fleet.infrastructure.distribuicoes import andamento_na_distribuicao
    from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado

    agent_id, instance_id, payload = _agent(envelope)
    a = build_fleet_adapters(db)
    a.outbox.append_event("agent.desired_state.status", agent_id, {
        "agent_id": agent_id, "agent_instance_id": instance_id,
        "revision_applied": payload.get("revision_applied"), "revision_target": payload.get("revision_target")})
    estado = montar_estado_desejado(db)
    resultado = estado.receber_andamento(agent_id, payload)
    a.transaction.commit()
    avisar(estado.agents_avisar)
    andamento_na_distribuicao(db, agent_id, payload)
    # Dados (ADR-071): a transferência da principal que esperava os testes de prontidão desta máquina anda.
    from modules.storage.dados.repositorio import andamento_da_implantacao

    andamento_da_implantacao(db, agent_id)
    return {"revision_applied": payload.get("revision_applied"), "pausou_versao": resultado.get("pausou", False)}


def _handle_implantacao_relatorio(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    """Relatório da implantação de uma versão (Fase 4): guarda o último por máquina, chave e versão, e completa o
    histórico da distribuição com cada etapa."""
    from modules.fleet.infrastructure.distribuicoes import relatorio_na_distribuicao
    from modules.fleet.infrastructure.implantacoes import montar_implantacoes

    agent_id, _, payload = _agent(envelope)
    resultado = montar_implantacoes(db).receber(agent_id, payload)
    if resultado["guardado"]:
        relatorio_na_distribuicao(db, agent_id, payload)
    return resultado


def _handle_dados_andamento(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    """Andamento de um passo nos dados de uma automação (ADR-071): o Storage guarda e manda o passo seguinte."""
    from modules.storage.dados.repositorio import receber_andamento

    agent_id, _, payload = _agent(envelope)
    return receber_andamento(db, agent_id, payload)


def _handle_sync_state(db: Session, envelope: dict[str, Any]) -> Any:
    agent_id, instance_id, payload = _agent(envelope)
    d = build_dispatch_adapters(db)
    return ReconcileAgentSyncState(
        d.executions, d.tasks, d.attempts, d.offers, d.reservations, d.locks, d.leases, d.automation_versions,
        d.reconciliations, d.outbox, d.transaction,
    ).execute(AgentSyncStateCommand(agent_id=agent_id, agent_instance_id=instance_id, payload=payload))


# --------------------------------------------------------------------------- Execução


def _handle_execution_accepted(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    offer_id = str(payload["execution_offer_id"])
    attempt_id = str(payload["execution_attempt_id"])
    d = build_dispatch_adapters(db)
    accepted = AcceptExecutionOffer(d.attempts, d.offers, d.commands, d.outbox, d.transaction).execute(
        offer_id=offer_id, attempt_id=attempt_id, agent_id=agent_id, agent_instance_id=instance_id)
    committed = CommitExecutionOffer(d.attempts, d.tasks, d.offers, d.leases, d.commands, d.outbox, d.transaction,
                                     reservations=d.reservations, locks=d.locks).execute(
        offer_id=offer_id, attempt_id=attempt_id, agent_id=agent_id, agent_instance_id=instance_id)
    return {"execution_offer_id": accepted.id, "status": accepted.status, "commit_command_id": committed.get("command_id")}


def _handle_execution_rejected(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    d = build_dispatch_adapters(db)
    offer = RejectExecutionOffer(d.attempts, d.tasks, d.offers, d.reservations, d.locks, d.commands, d.outbox, d.transaction).execute(
        offer_id=str(payload["execution_offer_id"]),
        attempt_id=str(payload["execution_attempt_id"]),
        agent_id=agent_id,
        agent_instance_id=instance_id,
        rejection_code=str(payload["rejection_code"]),
        rejection_details=payload.get("rejection_details") or {},
    )
    task_id = _attempt_task_id(d, offer.execution_attempt_id)
    task = d.tasks.get(task_id)
    resultado = {"execution_offer_id": offer.id, "status": offer.status, "rejection_code": offer.rejection_code}
    if task is None or task.status != "ready":
        # Job da fila: voltou para a fila com espera (não vai na hora de novo para a mesma máquina).
        return resultado
    redistribution = ScheduleTaskExecution(
        d.ready_tasks, d.attempts, d.offers, d.automation_versions, d.candidates, d.decisions, d.reservations, d.locks,
        d.commands, d.outbox, d.transaction,
    ).execute(str(task_id))
    return {**resultado, "redistribution": json_safe(redistribution)}


def _handle_execution_started(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    attempt_id = str(payload["execution_attempt_id"])
    offer_id = payload.get("execution_offer_id") or None
    d = build_dispatch_adapters(db)
    ActivateAttemptDispatchResources(d.reservations, d.outbox, d.transaction).execute(attempt_id, offer_id=offer_id)
    o = build_orchestration_adapters(db)
    details = HandleExecutionStarted(o.executions, o.tasks, o.attempts, o.offers, o.reservations, o.outbox, o.transaction).execute(
        attempt_id=attempt_id, offer_id=offer_id, agent_id=agent_id, agent_instance_id=instance_id, started_at=payload.get("started_at"))
    return {"execution_id": details.execution.id,
            "execution_attempt_id": details.current_attempt.id if details.current_attempt else None,
            "status": details.execution.status}


def _handle_execution_lease_renew(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    d = build_dispatch_adapters(db)
    lease = RenewExecutionLease(d.attempts, d.leases, d.outbox, d.transaction).execute(
        LeaseRenewalCommand(
            execution_attempt_id=str(payload["execution_attempt_id"]),
            lease_id=str(payload["lease_id"]),
            renewal_sequence=int(payload["renewal_sequence"]),
            running=bool(payload.get("running", True)),
            observed_at=_parse_optional_datetime(payload.get("observed_at")),
            agent_id=agent_id,
            agent_instance_id=instance_id,
        )
    )
    return _lease_result(lease)


def _lease_result(lease: Any) -> dict[str, Any]:
    return {"lease_id": lease.id, "status": str(lease.status), "expires_at": json_safe(lease.expires_at),
            "renewal_sequence": max(int(lease.renewal_sequence or 0), 1)}


def _handle_execution_event_batch(db: Session, envelope: dict[str, Any], *, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    agent_id, instance_id, original = _agent(envelope)
    payload = payload if payload is not None else original
    t = build_telemetry_adapters(db)
    ack = IngestExecutionEventBatch(
        t.attempts, t.events, t.acknowledgements, t.metrics, t.validator, t.masker, t.realtime, t.transaction,
        projector=t.projector,
    ).execute(
        EventBatchCommand(
            execution_attempt_id=str(payload["execution_attempt_id"]),
            events=list(payload["events"]),
            agent_id=agent_id,
            agent_instance_id=instance_id,
            message_id=envelope.get("message_id"),
            correlation_id=envelope.get("correlation_id"),
            causation_id=envelope.get("causation_id"),
        )
    )
    return telemetry_payload(ack)


def _handle_execution_terminal(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    message_type = envelope["message_type"]
    attempt_id = str(payload["execution_attempt_id"])
    parada_local = message_type == "execution.cancelled" and payload.get("parada_local")
    if parada_local:
        tentativa = _tentativa_da_parada_local(db, envelope)
        if tentativa.status in {"succeeded", "failed", "cancelled", "timed_out", "lost", "rejected", "expired"}:
            return _resultado_da_parada_local(tentativa, payload)
    telemetry_result = _handle_execution_event_batch(db, envelope, payload={
        "execution_attempt_id": attempt_id,
        "events": [{
            "event_id": payload.get("event_id") or f"{envelope['message_id']}:{payload['event_sequence']}",
            "event_sequence": payload["event_sequence"],
            "event_type": message_type,
            "occurred_at": payload.get("occurred_at") or envelope.get("sent_at"),
            "payload": {key: value for key, value in payload.items() if key not in {"event_id", "event_sequence", "occurred_at"}},
            **({"level": "ERROR"} if message_type in {"execution.failed", "execution.timed_out"} else {}),
        }],
    })
    d = build_dispatch_adapters(db)
    if parada_local:
        # A expiração também usa a trava do lease. Confira o estado após a
        # transação que gravou a telemetria, antes de aplicar o desfecho.
        d.leases.active_for_attempt(attempt_id)
        db.expire_all()
    o = build_orchestration_adapters(db)
    handler = {
        "execution.completed": HandleExecutionCompleted,
        "execution.failed": HandleExecutionFailed,
        "execution.cancelled": HandleExecutionCancelled,
        "execution.timed_out": HandleExecutionTimedOut,
    }[message_type]
    details = handler(o.executions, o.tasks, o.attempts, o.offers, o.reservations, o.automation_versions, o.outbox, o.transaction).execute(
        attempt_id=attempt_id, agent_id=agent_id, agent_instance_id=instance_id, payload=payload)
    if message_type == "execution.cancelled" and (not parada_local or details.current_attempt.status == "cancelled"):
        _complete_cancellation_request(d, str(payload.get("execution_id") or details.execution.id or ""))
    ReleaseAttemptDispatchResources(d.reservations, d.locks, d.leases, d.outbox, d.transaction).execute(attempt_id, message_type)
    d.transaction.commit()
    return (_resultado_da_parada_local(details.current_attempt, payload) if parada_local
            else {"telemetry": telemetry_result, "execution": details.to_payload()})


def _tentativa_da_parada_local(db: Session, envelope: dict[str, Any]):
    agent_id, instance_id, payload = _agent(envelope)
    tentativa = build_orchestration_adapters(db).attempts.get(str(payload["execution_attempt_id"]))
    if tentativa is None:
        raise ExecutionNotFound("ExecutionAttempt not found for local stop.")
    if tentativa.agent_id != agent_id or tentativa.agent_instance_id != instance_id:
        raise ExecutionSecurityError("ExecutionAttempt belongs to another Agent or AgentInstance.")
    return tentativa


def _resultado_da_parada_local(tentativa, payload: dict[str, Any]) -> dict[str, Any]:
    return {"parada_local": {"tentativa": tentativa.id, "pedido": payload["parada_local"]["id"],
                             "estado_oficial": tentativa.status}}


def _complete_cancellation_request(dispatch_adapters, execution_id: str) -> None:
    if not execution_id:
        return
    request = dispatch_adapters.cancellation_requests.current_for_execution(execution_id)
    if request is None:
        return
    dispatch_adapters.cancellation_requests.save(replace(request, status="completed", completed_at=utcnow()))


def _attempt_task_id(adapters, execution_attempt_id: str) -> str:
    attempt = adapters.attempts.get(execution_attempt_id)
    if attempt is None:
        raise ExecutionNotFound("ExecutionAttempt not found for rejected offer.")
    return attempt.task_execution_id


# --------------------------------------------------------------------------- Artefatos (bytes em PUT /agent-gateway/uploads/{id})


def _handle_artifact_created(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    s = build_storage_adapters(db)
    result = InitiateArtifactUpload(
        s.artifacts, s.artifact_uploads, s.stored_objects, s.upload_sessions, s.attempts, s.object_storage,
        s.temporary_urls, s.transaction,
    ).execute(
        InitiateArtifactUploadCommand(
            execution_attempt_id=str(payload["execution_attempt_id"]),
            name=str(payload["name"]),
            content_type=str(payload["content_type"]),
            size_bytes=payload.get("size_bytes"),
            sha256=payload.get("sha256"),
            metadata=payload.get("metadata") or {},
            artifact_id=payload.get("artifact_id"),
            agent_id=agent_id,
            agent_instance_id=instance_id,
            created_by=agent_id,
        )
    )
    return storage_payload(result)


def _handle_artifact_uploaded(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    s = build_storage_adapters(db)
    artifact = CompleteArtifactUpload(s.artifacts, s.stored_objects, s.upload_sessions, s.attempts, s.object_storage, s.transaction).execute(
        CompleteArtifactUploadCommand(
            artifact_id=str(payload["artifact_id"]),
            execution_attempt_id=payload.get("execution_attempt_id"),
            upload_session_id=payload.get("upload_session_id"),
            size_bytes=payload.get("size_bytes"),
            sha256=payload.get("sha256"),
            agent_id=agent_id,
            agent_instance_id=instance_id,
        )
    )
    _registrar_imagem_do_passo(db, artifact)
    return storage_payload(artifact)


_IMAGEM_DO_PASSO = re.compile(r"^passos[/\\](?P<imagem_id>[A-Za-z0-9_-]{1,80})\.jpg$")


def _registrar_imagem_do_passo(db: Session, artifact: Any) -> None:
    """Modo agente: ``passos/<imagem_id>.jpg`` que subiu como artefato vira a imagem do passo.

    Imagem recusada (vazia, corrompida) não derruba a confirmação do artefato: fica
    registrada como recusada, com o motivo, e a tela mostra o passo sem imagem."""
    from modules.storage.application.use_cases.objetos import LerObjeto
    from modules.telemetry.domain.imagens import ImagemInvalida
    from modules.telemetry.infrastructure.adapters.factory import build_registrar_imagem

    achado = _IMAGEM_DO_PASSO.match(getattr(artifact, "name", "") or "")
    if achado is None or not getattr(artifact, "stored_object_id", None):
        return
    adapters = build_storage_adapters(db)
    try:
        conteudo, _ = LerObjeto(adapters.object_storage, adapters.stored_objects).execute(artifact.stored_object_id)
        build_registrar_imagem(db).execute(attempt_id=artifact.execution_attempt_id, imagem_id=achado["imagem_id"],
                                           conteudo=conteudo, origem="agente")
    except ImagemInvalida as exc:
        logger.warning("imagem do passo %s recusada: %s", achado["imagem_id"], exc.motivo)
    except ImportError:
        # Sem a Pillow (requirements/base.txt), nenhuma imagem vira passo: a tela mostra "Imagem indisponível".
        logger.error("imagem do passo %s não registrada: falta a biblioteca Pillow no Portal (pip install -r "
                     "requirements/prod.txt)", achado["imagem_id"])


def _handle_artifact_failed(db: Session, envelope: dict[str, Any]) -> dict[str, Any]:
    agent_id, instance_id, payload = _agent(envelope)
    s = build_storage_adapters(db)
    artifact = FailArtifactUpload(s.artifacts, s.upload_sessions, s.attempts, s.transaction).execute(
        FailArtifactUploadCommand(
            artifact_id=str(payload["artifact_id"]),
            execution_attempt_id=payload.get("execution_attempt_id"),
            upload_session_id=payload.get("upload_session_id"),
            reason=str(payload["reason"]),
            agent_id=agent_id,
            agent_instance_id=instance_id,
        )
    )
    return storage_payload(artifact)


def _parse_optional_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


_HANDLERS: dict[str, Handler] = {
    "agent.heartbeat": _handle_heartbeat,
    "agent.profile.updated": _handle_profile,
    "agent.capacity.updated": _handle_capacity,
    "agent.capabilities.updated": _handle_capabilities,
    "agent.diagnostic.result": _handle_diagnostic_result,
    "agent.update.progress": _handle_update_progress,
    "agent.sync_state": _handle_sync_state,
    "agent.desired_state.status": _handle_desired_state_status,
    "agent.implantacao.relatorio": _handle_implantacao_relatorio,
    "agent.dados.andamento": _handle_dados_andamento,
    "agent.command.ack": _handle_command_ack,
    "execution.accepted": _handle_execution_accepted,
    "execution.rejected": _handle_execution_rejected,
    "execution.lease.renew": _handle_execution_lease_renew,
    "execution.started": _handle_execution_started,
    "execution.event.batch": _handle_execution_event_batch,
    "execution.completed": _handle_execution_terminal,
    "execution.failed": _handle_execution_terminal,
    "execution.cancelled": _handle_execution_terminal,
    "execution.timed_out": _handle_execution_terminal,
    "artifact.created": _handle_artifact_created,
    "artifact.uploaded": _handle_artifact_uploaded,
    "artifact.failed": _handle_artifact_failed,
}

# Todo tipo Agent -> Portal do contrato (o agent.connect é o handshake, tratado no endpoint).
SUPPORTED_AGENT_MESSAGES = frozenset({HANDSHAKE_MESSAGE, *_HANDLERS})
