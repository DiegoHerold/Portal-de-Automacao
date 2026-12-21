from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from modules.dispatch.application.dto import ExecutionLeaseDTO, LeaseRenewalCommand
from modules.dispatch.application.ports import (
    AgentCommandPort,
    ExecutionLeaseRepository,
    ExecutionOfferRepository,
    OfferReservationPort,
    OutboxPort,
    ResourceLockRepository,
    TransactionManager,
)
from modules.dispatch.domain.errors import (
    ExecutionAttemptNotFound,
    ExecutionLeaseNotFound,
    ExecutionOfferNotFound,
    OfferSecurityError,
    TaskNotDispatchable,
)
from modules.dispatch.domain.fila import espera_para_voltar, requisitos_sem_destino
from modules.dispatch.domain.lease import ExecutionLease
from modules.dispatch.domain.offer import ExecutionOffer, RejectionCode
from modules.dispatch.domain.states import ExecutionLeaseStatus, ExecutionOfferStatus
from modules.orchestration.application.dto import ExecutionAttemptDTO, ExecutionOfferDTO, TaskExecutionDTO
from modules.orchestration.application.ports import ExecutionAttemptRepository, TaskExecutionRepository
from modules.orchestration.domain.execution_attempt import ExecutionAttempt

# Job que já terminou, está sendo cancelado ou ficou perdido: não recebe commit nem volta para a fila.
TAREFA_ENCERRADA = {"succeeded", "failed", "cancelled", "timed_out", "skipped", "cancelling", "lost"}
TENTATIVA_ATIVA = {"offered", "accepted", "committed", "preparing", "running", "cancel_requested"}
MODALIDADE_OFFLINE = "offline_precommit_v1"


class AcceptExecutionOffer:
    def __init__(
        self,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        commands: AgentCommandPort,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.attempts = attempts
        self.offers = offers
        self.commands = commands
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, *, offer_id: str, attempt_id: str, agent_id: str, agent_instance_id: str) -> ExecutionOfferDTO:
        offer_dto = _require_offer(self.offers, offer_id)
        attempt_dto = _require_attempt(self.attempts, attempt_id)
        _ensure_offer_matches(offer_dto, attempt_dto, agent_id, agent_instance_id)
        if offer_dto.status in {ExecutionOfferStatus.ACCEPTED.value, ExecutionOfferStatus.COMMITTED.value}:
            self.transaction.commit()
            return offer_dto
        now = utcnow()
        offer = _offer_from_dto(offer_dto).accept(agent_id=agent_id, agent_instance_id=agent_instance_id, now=now)
        attempt = _attempt_from_dto(attempt_dto).mark_accepted(now)
        saved_offer = self.offers.save(_offer_to_dto(offer))
        self.attempts.save(_attempt_to_dto(attempt))
        self.commands.acknowledge_by_payload(agent_id, "execution.offer", "execution_offer_id", offer_id, "accepted", now)
        self.outbox.append_event("execution_offer.accepted", "execution_offer", saved_offer.id, {"execution_offer_id": saved_offer.id})
        self.transaction.commit()
        return saved_offer


class RejectExecutionOffer:
    def __init__(
        self,
        attempts: ExecutionAttemptRepository,
        tasks: TaskExecutionRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        locks: ResourceLockRepository,
        commands: AgentCommandPort,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.attempts = attempts
        self.tasks = tasks
        self.offers = offers
        self.reservations = reservations
        self.locks = locks
        self.commands = commands
        self.outbox = outbox
        self.transaction = transaction

    def execute(
        self,
        *,
        offer_id: str,
        attempt_id: str,
        agent_id: str,
        agent_instance_id: str,
        rejection_code: str,
        rejection_details: dict[str, Any] | None,
    ) -> ExecutionOfferDTO:
        offer_dto = _require_offer(self.offers, offer_id)
        attempt_dto = _require_attempt(self.attempts, attempt_id)
        _ensure_offer_matches(offer_dto, attempt_dto, agent_id, agent_instance_id)
        if offer_dto.status == ExecutionOfferStatus.REJECTED.value:
            self.transaction.commit()
            return offer_dto
        now = utcnow()
        code = RejectionCode(rejection_code)
        offer = _offer_from_dto(offer_dto).reject(agent_id=agent_id, agent_instance_id=agent_instance_id, code=code, details=rejection_details, now=now)
        attempt = _attempt_from_dto(attempt_dto).mark_rejected(code.value, str(rejection_details or ""), now)
        saved_offer = self.offers.save(_offer_to_dto(offer))
        self.attempts.save(_attempt_to_dto(attempt))
        task = self.tasks.get(attempt.task_execution_id)
        if task is not None and task.status not in TAREFA_ENCERRADA:
            falha = {"code": "AGENT_REJECTED", "agent_id": agent_id, "rejection_code": code.value,
                     "machine_id": ((task.requirements_snapshot or {}).get("dispatch") or {}).get("machine_id")}
            self.tasks.save(devolver_a_fila(task, now, falha) if task.enqueue_batch_id
                            else replace(task, status="ready", available_at=now, last_scheduling_failure=falha))
        self.reservations.release_for_offer(saved_offer.id, now)
        self.locks.release_for_attempt(attempt.id, now, "offer_rejected")
        self.commands.acknowledge_by_payload(agent_id, "execution.offer", "execution_offer_id", offer_id, "rejected", now)
        self.outbox.append_event("execution_offer.rejected", "execution_offer", saved_offer.id, {"execution_offer_id": saved_offer.id, "rejection_code": code.value})
        self.transaction.commit()
        return saved_offer


class CommitExecutionOffer:
    """O único commit de oferta do Portal (o Orchestration não tem outro).

    Só depois deste commit o Agent prepara e inicia. O lease vale ``lease_duration_seconds`` (600 s)
    mais ``lease_grace_seconds`` (60 s) de graça. Job que já terminou ou está sendo cancelado não
    recebe commit: a oferta é cancelada, as reservas e travas saem e o Agent recebe a recusa.
    """

    def __init__(
        self,
        attempts: ExecutionAttemptRepository,
        tasks: TaskExecutionRepository,
        offers: ExecutionOfferRepository,
        leases: ExecutionLeaseRepository,
        commands: AgentCommandPort,
        outbox: OutboxPort,
        transaction: TransactionManager,
        reservations: OfferReservationPort | None = None,
        locks: ResourceLockRepository | None = None,
        selar_offline: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self.attempts = attempts
        self.tasks = tasks
        self.offers = offers
        self.leases = leases
        self.commands = commands
        self.outbox = outbox
        self.transaction = transaction
        self.reservations = reservations
        self.locks = locks
        self.selar_offline = selar_offline

    def execute(self, *, offer_id: str, attempt_id: str, agent_id: str, agent_instance_id: str) -> dict[str, Any]:
        offer_dto = _require_offer(self.offers, offer_id)
        attempt_dto = _require_attempt(self.attempts, attempt_id)
        _ensure_offer_matches(offer_dto, attempt_dto, agent_id, agent_instance_id)
        existing_lease = self.leases.active_for_attempt(attempt_id)
        if offer_dto.status == ExecutionOfferStatus.COMMITTED.value and existing_lease is not None:
            self.transaction.commit()
            return {"offer": offer_dto, "lease": existing_lease, "command_id": None, "idempotent": True}
        now = utcnow()
        task = self.tasks.get(attempt_dto.task_execution_id)
        if task is None or task.status in TAREFA_ENCERRADA:
            self._abandon(offer_dto, attempt_dto, now)
            raise TaskNotDispatchable("O job já terminou ou está sendo cancelado: a oferta não recebe commit.")
        policy = offer_dto.requirements_snapshot.get("timeout_policy") if isinstance(offer_dto.requirements_snapshot.get("timeout_policy"), dict) else {}
        lease_duration = _positive_int(policy.get("lease_duration_seconds"), 600)
        lease_grace = _positive_int(policy.get("lease_grace_seconds"), 60)
        offline = offer_dto.requirements_snapshot.get("commit_mode") == MODALIDADE_OFFLINE
        if offline:
            lease_duration, lease_grace = 18 * 60, 0
        lease_expires_at = now + timedelta(seconds=lease_duration)
        lease = ExecutionLease.issue(
            id=new_id("lea"),
            execution_attempt_id=attempt_id,
            agent_id=agent_id,
            agent_instance_id=agent_instance_id,
            issued_at=now,
            expires_at=lease_expires_at,
            grace_until=lease_expires_at + timedelta(seconds=lease_grace),
        )
        offer = _offer_from_dto(offer_dto).commit(
            token_hash=hashlib.sha256(lease.id.encode("utf-8")).hexdigest(),
            token_expires_at=lease_expires_at,
            now=now,
        )
        attempt = _attempt_from_dto(attempt_dto).mark_committed(now)
        payload = {
            "execution_offer_id": offer.id,
            "execution_id": task.execution_id,
            "execution_attempt_id": attempt.id,
            "task_execution_id": attempt.task_execution_id,
            "lease_id": lease.id,
            "lease_expires_at": utc_text(lease.expires_at),
        }
        if offline:
            payload = self._preparar_offline(offer_dto, attempt_dto, payload, now, lease_expires_at)
        saved_offer = self.offers.save(_offer_to_dto(offer), commit_token_hash=hashlib.sha256(lease.id.encode("utf-8")).hexdigest())
        self.attempts.save(_attempt_to_dto(attempt))
        saved_lease = self.leases.add(_lease_to_dto(lease))
        # Formato de contracts/messages/portal-to-agent/execution-commit.schema.json: a identidade vai só no envelope.
        command = self.commands.create(
            agent_id,
            "execution.commit",
            payload,
            expires_at=lease_expires_at,
            agent_instance_id=agent_instance_id,
        )
        self.outbox.append_event("execution_offer.committed", "execution_offer", saved_offer.id, {"execution_offer_id": saved_offer.id, "lease_id": saved_lease.id, "command_id": command.id})
        self.transaction.commit()
        return {"offer": saved_offer, "lease": saved_lease, "command_id": command.id, "idempotent": False}

    def _preparar_offline(self, oferta: ExecutionOfferDTO, tentativa: ExecutionAttemptDTO, payload: dict[str, Any],
                          agora: datetime, fim: datetime) -> dict[str, Any]:
        preparo = oferta.requirements_snapshot.get("offline_authorization")
        if self.selar_offline is None or self.reservations is None or self.locks is None or not isinstance(preparo, dict):
            raise TaskNotDispatchable("A oferta offline exige assinatura delegada, preparo e reservas.")
        if (not tentativa.machine_id or preparo.get("machine_id") != tentativa.machine_id
                or preparo.get("agent_id") != tentativa.agent_id
                or preparo.get("automation_key") not in {"teste-agent-ok", "teste-agent-cancelamento"}):
            raise TaskNotDispatchable("O preparo offline difere da máquina ou está fora do piloto.")

        reservas = [r for r in self.reservations.list_for_attempt(tentativa.id) if r.execution_offer_id == oferta.id]
        if (not reservas or any(r.agent_id != tentativa.agent_id or r.agent_instance_id != tentativa.agent_instance_id
                                or r.task_execution_id != tentativa.task_execution_id
                                or r.pool_type != "background" or r.units < 1 or r.status not in {"pending", "reserved"}
                                or _naive(r.expires_at) < _naive(fim) for r in reservas)):
            raise TaskNotDispatchable("O início offline exige reserva de segundo plano até o fim do lease.")
        chaves = self.locks.list_for_attempt(tentativa.id)
        if not chaves or any(r.agent_id != tentativa.agent_id or r.status != "active"
                             or _naive(r.expires_at) < _naive(fim) for r in chaves):
            raise TaskNotDispatchable("O início offline exige travas de trabalho válidas até o fim do lease.")
        dados = {
            **preparo,
            "schema_version": 1,
            "scope": "execute_offline",
            "authorization_id": str(uuid4()),
            "issued_at": utc_text(agora),
            "not_before": utc_text(agora),
            "start_before": utc_text(fim - timedelta(minutes=3)),
            "reservation_id": reservas[0].id,
            "reservation_ids": sorted(r.id for r in reservas),
            "resource_keys": sorted({r.normalized_key for r in chaves}),
        }
        assinado = self.selar_offline(payload, dados)
        self.reservations.convert_for_offer(oferta.id, agora)
        return assinado

    def _abandon(self, offer: ExecutionOfferDTO, attempt: ExecutionAttemptDTO, now: datetime) -> None:
        """Oferta de um job encerrado: cancela a oferta e a tentativa e solta o que estava reservado."""
        if offer.status in {ExecutionOfferStatus.PENDING.value, ExecutionOfferStatus.ACCEPTED.value}:
            self.offers.save(replace(offer, status=ExecutionOfferStatus.CANCELLED.value, responded_at=offer.responded_at or now))
        if attempt.status in {"offered", "accepted"}:
            self.attempts.save(replace(attempt, status="cancelled", completed_at=now, error_code="TASK_NOT_DISPATCHABLE",
                                       error_message="O job terminou ou foi cancelado antes do commit."))
        if self.reservations is not None:
            self.reservations.release_for_offer(offer.id, now)
        if self.locks is not None:
            self.locks.release_for_attempt(attempt.id, now, "task_not_dispatchable")
        self.outbox.append_event("execution_offer.cancelled", "execution_offer", offer.id, {"execution_offer_id": offer.id, "reason": "task_not_dispatchable"})
        self.transaction.commit()


class ExpireExecutionOffer:
    def __init__(
        self,
        attempts: ExecutionAttemptRepository,
        tasks: TaskExecutionRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        locks: ResourceLockRepository,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.attempts = attempts
        self.tasks = tasks
        self.offers = offers
        self.reservations = reservations
        self.locks = locks
        self.outbox = outbox
        self.transaction = transaction

    def execute_due(self, *, limit: int = 100) -> dict[str, int]:
        now = utcnow()
        expired = 0
        for offer in self.offers.due_for_expiration(now, limit=limit):
            self._expire_one(offer, now)
            expired += 1
        self.transaction.commit()
        return {"expired": expired}

    def _expire_one(self, offer_dto: ExecutionOfferDTO, now: datetime) -> ExecutionOfferDTO:
        if offer_dto.status == ExecutionOfferStatus.EXPIRED.value:
            return offer_dto
        saved = self.offers.save(_offer_to_dto(_offer_from_dto(offer_dto).expire(now)))
        attempt_dto = self.attempts.get(offer_dto.execution_attempt_id)
        # A tentativa pode já ter saído por outro caminho (cancelada antes do commit): só a oferta vence.
        if attempt_dto is not None and attempt_dto.status in {"offered", "accepted"}:
            attempt = self.attempts.save(_attempt_to_dto(_attempt_from_dto(attempt_dto).mark_expired(now)))
            task = self.tasks.get(attempt.task_execution_id)
            if task is not None and task.status not in TAREFA_ENCERRADA:
                falha = {"code": "OFFER_EXPIRED", "offer_id": saved.id}
                self.tasks.save(devolver_a_fila(task, now, falha) if task.enqueue_batch_id
                                else replace(task, status="ready", available_at=now, last_scheduling_failure=falha))
        self.reservations.release_for_offer(saved.id, now)
        self.locks.release_for_attempt(offer_dto.execution_attempt_id, now, "offer_expired")
        self.outbox.append_event("execution_offer.expired", "execution_offer", saved.id, {"execution_offer_id": saved.id})
        return saved


class RenewExecutionLease:
    """Renova o lease da tentativa. Lease ``suspect`` (passou do prazo sem renovação) volta a
    ``active`` se a renovação chega dentro da graça. Fora disso, o lease não muda e o ``portal.ack``
    leva o status (``expired``, ``revoked``, ``completed``): o Agent para a execução."""

    def __init__(self, attempts: ExecutionAttemptRepository, leases: ExecutionLeaseRepository, outbox: OutboxPort, transaction: TransactionManager) -> None:
        self.attempts = attempts
        self.leases = leases
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, command: LeaseRenewalCommand) -> ExecutionLeaseDTO:
        attempt = self.attempts.get(command.execution_attempt_id)
        if attempt is None or attempt.agent_id != command.agent_id or attempt.agent_instance_id != command.agent_instance_id:
            self.transaction.rollback()
            raise ExecutionAttemptNotFound("ExecutionAttempt not found for this Agent and AgentInstance.")
        lease = self.leases.get(command.lease_id)
        if lease is None or lease.execution_attempt_id != command.execution_attempt_id \
                or lease.agent_id != command.agent_id or lease.agent_instance_id != command.agent_instance_id:
            self.transaction.rollback()
            raise ExecutionLeaseNotFound("ExecutionLease not found for this attempt.")
        now = utcnow()
        reactivated = lease.status == ExecutionLeaseStatus.SUSPECT.value and _naive(lease.grace_until) >= _naive(now) \
            and attempt.status in TENTATIVA_ATIVA
        if reactivated:
            lease = replace(lease, status=ExecutionLeaseStatus.ACTIVE.value)
        if lease.status != ExecutionLeaseStatus.ACTIVE.value:
            self.transaction.commit()
            return lease
        duration = max(int((_naive(lease.expires_at) - _naive(lease.issued_at)).total_seconds()), 60)
        grace = max(int((_naive(lease.grace_until) - _naive(lease.expires_at)).total_seconds()), 30)
        renewed = ExecutionLease(
            id=lease.id,
            execution_attempt_id=lease.execution_attempt_id,
            agent_id=lease.agent_id,
            agent_instance_id=lease.agent_instance_id,
            status=ExecutionLeaseStatus.ACTIVE,
            issued_at=lease.issued_at,
            expires_at=lease.expires_at,
            last_renewed_at=lease.last_renewed_at,
            renewal_sequence=lease.renewal_sequence,
            grace_until=lease.grace_until,
            revoked_at=lease.revoked_at,
            revocation_reason=lease.revocation_reason,
        ).renew(
            renewal_sequence=command.renewal_sequence,
            now=now,
            expires_at=now + timedelta(seconds=duration),
            grace_until=now + timedelta(seconds=duration + grace),
        )
        saved = self.leases.save(_lease_to_dto(renewed))
        self.outbox.append_event("execution_lease.renewed", "execution_attempt", attempt.id, {"execution_attempt_id": attempt.id, "lease_id": saved.id, "renewal_sequence": saved.renewal_sequence, "reactivated": reactivated})
        self.transaction.commit()
        return saved


class ActivateAttemptDispatchResources:
    def __init__(self, reservations: OfferReservationPort, outbox: OutboxPort, transaction: TransactionManager) -> None:
        self.reservations = reservations
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, execution_attempt_id: str, offer_id: str | None = None) -> dict[str, Any]:
        now = utcnow()
        if offer_id:
            self.reservations.convert_for_offer(offer_id, now)
        self.outbox.append_event("dispatch.resources.activated", "execution_attempt", execution_attempt_id, {"execution_attempt_id": execution_attempt_id, "offer_id": offer_id})
        return {"execution_attempt_id": execution_attempt_id, "offer_id": offer_id, "status": "active"}


class ReleaseAttemptDispatchResources:
    def __init__(self, reservations: OfferReservationPort, locks: ResourceLockRepository, leases: ExecutionLeaseRepository, outbox: OutboxPort, transaction: TransactionManager) -> None:
        self.reservations = reservations
        self.locks = locks
        self.leases = leases
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, execution_attempt_id: str, reason: str) -> dict[str, Any]:
        now = utcnow()
        self.reservations.release_for_attempt(execution_attempt_id, now, reason)
        self.locks.release_for_attempt(execution_attempt_id, now, reason)
        lease = self.leases.active_for_attempt(execution_attempt_id)
        if lease is not None:
            self.leases.save(replace(lease, status="completed", revoked_at=now, revocation_reason=reason))
        self.outbox.append_event("dispatch.resources.released", "execution_attempt", execution_attempt_id, {"execution_attempt_id": execution_attempt_id, "reason": reason})
        return {"execution_attempt_id": execution_attempt_id, "released": True}


def devolver_a_fila(task: TaskExecutionDTO, now: datetime, falha: dict[str, Any]) -> TaskExecutionDTO:
    """Job da fila que o Agent recusou (ou cuja oferta venceu) volta para a fila, sem a máquina, o Agent
    e a trava de tela que a fila tinha escolhido, e espera antes de ser entregue de novo: não vai na hora
    para a mesma máquina. Recusa não é falha da automação."""
    return replace(task, status="queued", available_at=now + espera_para_voltar(task.scheduling_attempts),
                   next_scheduling_attempt_at=None, last_scheduling_failure=falha,
                   requirements_snapshot=requisitos_sem_destino(task.requirements_snapshot))


def _ensure_offer_matches(offer: ExecutionOfferDTO, attempt: ExecutionAttemptDTO, agent_id: str, agent_instance_id: str) -> None:
    if offer.execution_attempt_id != attempt.id or offer.agent_id != agent_id or offer.agent_instance_id != agent_instance_id:
        raise OfferSecurityError("Offer, attempt, Agent and AgentInstance do not match.")


def _require_attempt(attempts: ExecutionAttemptRepository, attempt_id: str) -> ExecutionAttemptDTO:
    attempt = attempts.get(attempt_id)
    if attempt is None:
        raise ExecutionAttemptNotFound("ExecutionAttempt not found.")
    return attempt


def _require_offer(offers: ExecutionOfferRepository, offer_id: str) -> ExecutionOfferDTO:
    offer = offers.get(offer_id)
    if offer is None:
        raise ExecutionOfferNotFound("ExecutionOffer not found.")
    return offer


def _offer_from_dto(dto: ExecutionOfferDTO) -> ExecutionOffer:
    return ExecutionOffer(
        id=dto.id,
        execution_attempt_id=dto.execution_attempt_id,
        agent_id=dto.agent_id,
        agent_instance_id=dto.agent_instance_id,
        status=ExecutionOfferStatus(dto.status),
        requirements_snapshot=dto.requirements_snapshot,
        offered_at=dto.offered_at,
        expires_at=dto.expires_at,
        responded_at=dto.responded_at,
        accepted_at=dto.accepted_at,
        committed_at=dto.committed_at,
        rejection_code=RejectionCode(dto.rejection_code) if dto.rejection_code else None,
        rejection_details=dto.rejection_details,
        correlation_id=dto.correlation_id,
        commit_token_expires_at=dto.commit_token_expires_at,
    )


def _offer_to_dto(offer: ExecutionOffer) -> ExecutionOfferDTO:
    return ExecutionOfferDTO(
        id=offer.id,
        execution_attempt_id=offer.execution_attempt_id,
        agent_id=offer.agent_id,
        agent_instance_id=offer.agent_instance_id,
        status=offer.status.value,
        requirements_snapshot=offer.requirements_snapshot,
        offered_at=offer.offered_at,
        expires_at=offer.expires_at,
        responded_at=offer.responded_at,
        accepted_at=offer.accepted_at,
        committed_at=offer.committed_at,
        rejection_code=offer.rejection_code.value if offer.rejection_code else None,
        rejection_details=offer.rejection_details,
        correlation_id=offer.correlation_id,
        commit_token_expires_at=offer.commit_token_expires_at,
    )


def _attempt_from_dto(dto: ExecutionAttemptDTO) -> ExecutionAttempt:
    from modules.orchestration.domain.states import ExecutionAttemptStatus

    return ExecutionAttempt(
        id=dto.id,
        task_execution_id=dto.task_execution_id,
        attempt_number=dto.attempt_number,
        agent_id=dto.agent_id,
        agent_instance_id=dto.agent_instance_id,
        status=ExecutionAttemptStatus(dto.status),
        runtime_version_id=dto.runtime_version_id,
        package_id=dto.package_id,
        offer_id=dto.offer_id,
        created_at=dto.created_at,
        offered_at=dto.offered_at,
        accepted_at=dto.accepted_at,
        committed_at=dto.committed_at,
        preparing_at=dto.preparing_at,
        started_at=dto.started_at,
        completed_at=dto.completed_at,
        error_code=dto.error_code,
        error_message=dto.error_message,
        exit_code=dto.exit_code,
        output=dto.output,
        result=dto.result,
        resource_usage=dto.resource_usage,
        executor_type=dto.executor_type,
        executor_id=dto.executor_id,
        machine_id=dto.machine_id,
    )


def _attempt_to_dto(attempt: ExecutionAttempt) -> ExecutionAttemptDTO:
    return ExecutionAttemptDTO(
        id=attempt.id,
        task_execution_id=attempt.task_execution_id,
        attempt_number=attempt.attempt_number,
        agent_id=attempt.agent_id,
        agent_instance_id=attempt.agent_instance_id,
        status=attempt.status.value,
        runtime_version_id=attempt.runtime_version_id,
        package_id=attempt.package_id,
        offer_id=attempt.offer_id,
        created_at=attempt.created_at,
        offered_at=attempt.offered_at,
        accepted_at=attempt.accepted_at,
        committed_at=attempt.committed_at,
        preparing_at=attempt.preparing_at,
        started_at=attempt.started_at,
        completed_at=attempt.completed_at,
        error_code=attempt.error_code,
        error_message=attempt.error_message,
        exit_code=attempt.exit_code,
        output=attempt.output,
        result=attempt.result,
        resource_usage=attempt.resource_usage,
        executor_type=attempt.executor_type,
        executor_id=attempt.executor_id,
        machine_id=attempt.machine_id,
    )


def _lease_to_dto(lease: ExecutionLease) -> ExecutionLeaseDTO:
    return ExecutionLeaseDTO(
        id=lease.id,
        execution_attempt_id=lease.execution_attempt_id,
        agent_id=lease.agent_id,
        agent_instance_id=lease.agent_instance_id,
        status=lease.status.value if hasattr(lease.status, "value") else str(lease.status),
        issued_at=lease.issued_at,
        expires_at=lease.expires_at,
        last_renewed_at=lease.last_renewed_at,
        renewal_sequence=lease.renewal_sequence,
        grace_until=lease.grace_until,
        revoked_at=lease.revoked_at,
        revocation_reason=lease.revocation_reason,
    )


def _positive_int(value: Any, default: int) -> int:
    try:
        candidate = int(value)
    except (TypeError, ValueError):
        return default
    return candidate if candidate > 0 else default


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


def utc_text(value: datetime) -> str:
    """RFC 3339 em UTC com ``Z`` (formato do protocolo)."""
    value = value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"
