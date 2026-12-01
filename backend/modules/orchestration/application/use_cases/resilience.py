from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from modules.dispatch.application.dto import CancellationRequestDTO, RetryScheduleDTO
from modules.dispatch.application.ports import (
    AgentCommandPort,
    CancellationRequestRepository,
    ExecutionLeaseRepository,
    OfferReservationPort,
    OutboxPort,
    ResourceLockRepository,
    RetryScheduleRepository,
    TransactionManager,
)
from modules.orchestration.application.dto import ActorDTO, ExecutionAttemptDTO, ExecutionDTO, TaskExecutionDTO
from modules.orchestration.application.ports import ExecutionAttemptRepository, ExecutionRepository, TaskExecutionRepository


TERMINAL_EXECUTION_STATUSES = {"succeeded", "failed", "cancelled", "timed_out"}
TERMINAL_TASK_STATUSES = {"succeeded", "failed", "cancelled", "timed_out", "skipped"}
ACTIVE_ATTEMPT_STATUSES = {"offered", "accepted", "committed", "preparing", "running", "cancel_requested"}


class EvaluateRetryPolicy:
    def execute(self, task: TaskExecutionDTO, attempt: ExecutionAttemptDTO, *, reason: str, error_code: str | None = None) -> dict[str, Any]:
        policy = task.retry_policy or {}
        max_attempts = _positive_int(policy.get("max_attempts"), _positive_int(policy.get("max_retries"), 0) + 1)
        if attempt.attempt_number >= max_attempts:
            return {"retry": False, "reason": "max_attempts_reached", "max_attempts": max_attempts}
        non_retryable = set(policy.get("non_retryable_error_codes") or [])
        if error_code and error_code in non_retryable:
            return {"retry": False, "reason": "non_retryable_error_code", "error_code": error_code}
        if policy.get("execution_mode") == "interactive" and not bool(policy.get("safe_to_retry", False)):
            return {"retry": False, "reason": "screen_automation_not_safe_to_retry"}
        if reason == "lost" and not bool(policy.get("retry_on_lost", False)):
            return {"retry": False, "reason": "retry_on_lost_disabled"}
        if reason == "timeout" and not bool(policy.get("retry_on_timeout", False)):
            return {"retry": False, "reason": "retry_on_timeout_disabled"}
        retryable = set(policy.get("retryable_error_codes") or [])
        if retryable and error_code and error_code not in retryable and reason not in {"lost", "timeout"}:
            return {"retry": False, "reason": "error_code_not_retryable", "error_code": error_code}
        initial = _positive_int(policy.get("initial_delay_seconds"), 5)
        max_delay = _positive_int(policy.get("max_delay_seconds"), 300)
        multiplier = policy.get("backoff_multiplier") if isinstance(policy.get("backoff_multiplier"), (int, float)) else 2
        delay = min(max_delay, int(initial * (float(multiplier) ** max(attempt.attempt_number - 1, 0))))
        return {"retry": True, "delay_seconds": delay, "next_attempt_number": attempt.attempt_number + 1, "max_attempts": max_attempts}


class ScheduleTaskRetry:
    def __init__(self, tasks: TaskExecutionRepository, attempts: ExecutionAttemptRepository, retry_schedules: RetryScheduleRepository, outbox: OutboxPort, transaction: TransactionManager) -> None:
        self.tasks = tasks
        self.attempts = attempts
        self.retry_schedules = retry_schedules
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, *, task_execution_id: str, source_attempt_id: str, reason: str, error_code: str | None = None) -> dict[str, Any]:
        task = _require_task(self.tasks, task_execution_id)
        attempt = _require_attempt(self.attempts, source_attempt_id)
        decision = EvaluateRetryPolicy().execute(task, attempt, reason=reason, error_code=error_code)
        if not decision.get("retry"):
            return decision
        now = utcnow()
        available_at = now + timedelta(seconds=int(decision["delay_seconds"]))
        saved_task = self.tasks.save(
            replace(
                task,
                status="ready",
                ready_at=now,
                available_at=available_at,
                next_scheduling_attempt_at=available_at,
                last_scheduling_failure={"code": "RETRY_SCHEDULED", "reason": reason, "source_attempt_id": source_attempt_id},
            )
        )
        schedule = self.retry_schedules.add(
            RetryScheduleDTO(
                id=new_id("retry"),
                task_execution_id=task.id,
                source_attempt_id=attempt.id,
                attempt_number=attempt.attempt_number + 1,
                retry_number=attempt.attempt_number,
                reason=reason,
                error_code=error_code,
                status="scheduled",
                available_at=available_at,
                created_at=now,
            )
        )
        self.outbox.append_event("execution.retry_scheduled", "task_execution", task.id, {"task_execution_id": task.id, "retry_schedule_id": schedule.id, "available_at": available_at.isoformat()})
        self.transaction.commit()
        return {"retry": True, "retry_schedule_id": schedule.id, "available_at": available_at, "task_execution_id": saved_task.id}


class RequestExecutionCancellation:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        cancellation_requests: CancellationRequestRepository,
        commands: AgentCommandPort,
        reservations: OfferReservationPort,
        locks: ResourceLockRepository,
        leases: ExecutionLeaseRepository,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.cancellation_requests = cancellation_requests
        self.commands = commands
        self.reservations = reservations
        self.locks = locks
        self.leases = leases
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, execution_id: str, *, actor: ActorDTO, reason: str | None = None, modo: str = "agora") -> dict[str, Any]:
        execution = _require_execution(self.executions, execution_id)
        if execution.status in TERMINAL_EXECUTION_STATUSES:
            self.transaction.commit()
            return {"execution_id": execution.id, "status": execution.status, "idempotent": True}
        if modo == "apos_item":
            return self._apos_item(execution, actor=actor, reason=reason)
        current = self.cancellation_requests.current_for_execution(execution_id)
        if current is not None:
            self.transaction.commit()
            return {"execution_id": execution.id, "cancellation_request_id": current.id, "status": current.status, "idempotent": True}
        now = utcnow()
        tasks = self.tasks.list_for_execution(execution_id)
        attempts = self.attempts.list_for_execution(execution_id)
        active_attempt = _current_active_attempt(attempts)
        task = next((item for item in reversed(tasks) if item.status not in TERMINAL_TASK_STATUSES), tasks[-1] if tasks else None)
        if task is None or active_attempt is None or active_attempt.status in {"created", "offered", "accepted"}:
            for item in tasks:
                if item.status not in TERMINAL_TASK_STATUSES:
                    self.tasks.save(replace(item, status="cancelled", completed_at=now, failure_summary=reason or "Execution cancelled before dispatch."))
            self.executions.save(replace(execution, status="cancelled", completed_at=now, failure_summary=reason or "Execution cancelled before dispatch."))
            if active_attempt is not None:
                self.attempts.save(replace(active_attempt, status="cancelled", completed_at=now, error_code="EXECUTION_CANCELLED", error_message=reason))
                self.reservations.release_for_attempt(active_attempt.id, now, "cancelled_before_start")
                self.locks.release_for_attempt(active_attempt.id, now, "cancelled_before_start")
            request = self.cancellation_requests.add(
                CancellationRequestDTO(
                    id=new_id("can"),
                    execution_id=execution.id,
                    task_execution_id=task.id if task else None,
                    execution_attempt_id=active_attempt.id if active_attempt else None,
                    status="confirmed",
                    requested_by=actor.actor_id,
                    reason=reason,
                    requested_at=now,
                    completed_at=now,
                )
            )
            self.outbox.append_event("execution.cancelled", "execution", execution.id, {"execution_id": execution.id, "cancellation_request_id": request.id})
            self.transaction.commit()
            return {"execution_id": execution.id, "status": "cancelled", "cancellation_request_id": request.id}

        policy = task.timeout_policy or {}
        graceful = _positive_int(policy.get("graceful_cancel_seconds"), 30)
        force = _positive_int(policy.get("force_cancel_seconds"), 120)
        graceful_until = now + timedelta(seconds=graceful)
        force_after = now + timedelta(seconds=force)
        # contracts/messages/portal-to-agent/execution-cancel.schema.json: cancelar agora, com prazo e força.
        payload = {
            "execution_id": execution.id,
            "task_execution_id": active_attempt.task_execution_id,
            "execution_attempt_id": active_attempt.id,
            "mode": "agora",
            "reason": (reason or "cancel_requested")[:200],
            "graceful_until": _utc_text(graceful_until),
            "force_after": _utc_text(force_after),
        }
        if actor.actor_id:
            payload["requested_by"] = str(actor.actor_id)[:128]
        command = self.commands.create(
            active_attempt.agent_id,
            "execution.cancel",
            payload,
            expires_at=force_after,
            agent_instance_id=active_attempt.agent_instance_id,
        )
        self.executions.save(replace(execution, status="cancelling", started_at=execution.started_at or now))
        self.tasks.save(replace(task, status="cancelling", started_at=task.started_at or now))
        self.attempts.save(replace(active_attempt, status="cancel_requested", error_code="CANCEL_REQUESTED", error_message=reason))
        # Uma execução com vários jobs (um por item) pode ter outras tentativas rodando ao mesmo tempo no modo agente:
        # cada uma recebe o mesmo pedido (o fim de cada uma chega como sempre).
        por_tarefa = {item.id: item for item in tasks}
        por_tarefa[task.id] = replace(task, status="cancelling", started_at=task.started_at or now)
        if (do_ativo := por_tarefa.get(active_attempt.task_execution_id)) is not None and do_ativo.status not in TERMINAL_TASK_STATUSES                 and do_ativo.status != "cancelling":
            self.tasks.save(replace(do_ativo, status="cancelling", started_at=do_ativo.started_at or now))
            por_tarefa[do_ativo.id] = replace(do_ativo, status="cancelling")
        for outra in _agent_attempts_running(attempts, excluir=active_attempt.id):
            self.commands.create(outra.agent_id, "execution.cancel", {**payload, "task_execution_id": outra.task_execution_id,
                                                                      "execution_attempt_id": outra.id},
                                 expires_at=force_after, agent_instance_id=outra.agent_instance_id)
            self.attempts.save(replace(outra, status="cancel_requested", error_code="CANCEL_REQUESTED", error_message=reason))
            if (sua := por_tarefa.get(outra.task_execution_id)) is not None and sua.status not in TERMINAL_TASK_STATUSES                     and sua.status != "cancelling":
                self.tasks.save(replace(sua, status="cancelling", started_at=sua.started_at or now))
                por_tarefa[sua.id] = replace(sua, status="cancelling")
        request = self.cancellation_requests.add(
            CancellationRequestDTO(
                id=new_id("can"),
                execution_id=execution.id,
                task_execution_id=task.id,
                execution_attempt_id=active_attempt.id,
                status="command_sent",
                requested_by=actor.actor_id,
                reason=reason,
                requested_at=now,
                graceful_until=graceful_until,
                force_after=force_after,
                command_id=command.id,
            )
        )
        self.outbox.append_event("execution.cancel_requested", "execution", execution.id, {"execution_id": execution.id, "execution_attempt_id": active_attempt.id, "command_id": command.id})
        self.transaction.commit()
        return {"execution_id": execution.id, "status": "cancelling", "cancellation_request_id": request.id, "command_id": command.id}

    def _apos_item(self, execution: Any, *, actor: ActorDTO, reason: str | None) -> dict[str, Any]:
        """Parar depois do item (Fase 5, etapa 3): só o ``execution.cancel`` com ``mode: apos_item`` ao Agent de cada
        tentativa em andamento (um job por item: várias podem rodar juntas). Nada muda de estado aqui: a automação termina o item atual, não começa outro e declara o fim, que
        chega como sempre. Sem tentativa rodando, não há o que avisar."""
        avisadas = []
        for tentativa in _agent_attempts_running(self.attempts.list_for_execution(execution.id)):
            payload = {
                "execution_id": execution.id,
                "task_execution_id": tentativa.task_execution_id,
                "execution_attempt_id": tentativa.id,
                "mode": "apos_item",
                "reason": (reason or "parar depois do item")[:200],
            }
            if actor.actor_id:
                payload["requested_by"] = str(actor.actor_id)[:128]
            avisadas.append(self.commands.create(tentativa.agent_id, "execution.cancel", payload,
                                                 expires_at=utcnow() + timedelta(hours=12),
                                                 agent_instance_id=tentativa.agent_instance_id).id)
        self.transaction.commit()
        return {"execution_id": execution.id, "status": execution.status, "avisadas": len(avisadas), "command_ids": avisadas}


class ForceCancelExecutionAttempt:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        cancellation_requests: CancellationRequestRepository,
        reservations: OfferReservationPort,
        locks: ResourceLockRepository,
        leases: ExecutionLeaseRepository,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.cancellation_requests = cancellation_requests
        self.reservations = reservations
        self.locks = locks
        self.leases = leases
        self.outbox = outbox
        self.transaction = transaction

    def execute_due(self, *, limit: int = 100) -> dict[str, int]:
        now = utcnow()
        count = 0
        for request in self.cancellation_requests.due_for_force(now, limit=limit):
            if request.execution_attempt_id:
                attempt = self.attempts.get(request.execution_attempt_id)
                if attempt is not None and attempt.status in ACTIVE_ATTEMPT_STATUSES:
                    self.attempts.save(replace(attempt, status="lost", completed_at=now, error_code="FORCED_CANCELLATION", error_message="Cancellation was forced after grace period. Agent process may still be running locally."))
                    self.reservations.release_for_attempt(attempt.id, now, "forced_cancellation")
                    self.locks.release_for_attempt(attempt.id, now, "forced_cancellation")
                    lease = self.leases.active_for_attempt(attempt.id)
                    if lease is not None:
                        self.leases.save(replace(lease, status="revoked", revoked_at=now, revocation_reason="forced_cancellation"))
            execution = self.executions.get(request.execution_id)
            if execution is not None and execution.status not in TERMINAL_EXECUTION_STATUSES:
                self.executions.save(replace(execution, status="cancelled", completed_at=now, failure_summary="Forced cancellation applied; Agent process may still be running locally."))
            if request.task_execution_id:
                task = self.tasks.get(request.task_execution_id)
                if task is not None and task.status not in TERMINAL_TASK_STATUSES:
                    self.tasks.save(replace(task, status="cancelled", completed_at=now, failure_summary="Forced cancellation applied."))
            self.cancellation_requests.save(replace(request, status="forced", completed_at=now))
            self.outbox.append_event("execution.cancel_forced", "execution", request.execution_id, {"execution_id": request.execution_id, "cancellation_request_id": request.id})
            count += 1
        self.transaction.commit()
        return {"forced": count}


class DetectLostAttempts:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        leases: ExecutionLeaseRepository,
        retry_schedules: RetryScheduleRepository,
        reservations: OfferReservationPort,
        locks: ResourceLockRepository,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.leases = leases
        self.retry_schedules = retry_schedules
        self.reservations = reservations
        self.locks = locks
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, *, limit: int = 100) -> dict[str, int]:
        now = utcnow()
        lost = 0
        retried = 0
        for lease in self.leases.due_for_expiration(now, limit=limit):
            attempt = self.attempts.get(lease.execution_attempt_id)
            if attempt is None or attempt.status not in ACTIVE_ATTEMPT_STATUSES:
                self.leases.save(replace(lease, status="completed", revoked_at=now, revocation_reason="attempt_already_terminal"))
                continue
            task = _require_task(self.tasks, attempt.task_execution_id)
            execution = _require_execution(self.executions, task.execution_id)
            self.leases.save(replace(lease, status="expired"))
            self.attempts.save(replace(attempt, status="lost", completed_at=now, error_code="LEASE_EXPIRED", error_message="Execution lease expired after grace period."))
            self.reservations.release_for_attempt(attempt.id, now, "attempt_lost")
            # A trava de tela fica: a máquina pode ainda estar rodando; quem libera é a pessoa
            # que decide continuar ou recomeçar.
            self.locks.release_for_attempt(attempt.id, now, "attempt_lost", keep_scopes=("maquina_tela",))
            decision = EvaluateRetryPolicy().execute(task, attempt, reason="lost", error_code="LEASE_EXPIRED")
            if decision.get("retry"):
                available_at = now + timedelta(seconds=int(decision["delay_seconds"]))
                self.tasks.save(replace(task, status="ready", available_at=available_at, next_scheduling_attempt_at=available_at, last_scheduling_failure={"code": "ATTEMPT_LOST", "source_attempt_id": attempt.id}))
                self.executions.save(replace(execution, status="pending"))
                self.retry_schedules.add(
                    RetryScheduleDTO(
                        id=new_id("retry"),
                        task_execution_id=task.id,
                        source_attempt_id=attempt.id,
                        attempt_number=attempt.attempt_number + 1,
                        retry_number=attempt.attempt_number,
                        reason="lost",
                        error_code="LEASE_EXPIRED",
                        status="scheduled",
                        available_at=available_at,
                        created_at=now,
                    )
                )
                retried += 1
            else:
                # Perdido: não volta sozinho para a fila. Uma pessoa escolhe continuar ou recomeçar.
                self.tasks.save(replace(task, status="lost", lost_at=now,
                                        failure_summary="Máquina sem sinal: job perdido, aguardando decisão."))
            self.outbox.append_event("execution_attempt.lost", "execution_attempt", attempt.id, {"execution_attempt_id": attempt.id, "lease_id": lease.id, "retry": bool(decision.get("retry"))})
            lost += 1
        self.transaction.commit()
        return {"lost": lost, "retried": retried}


def _agent_attempts_running(attempts: list[ExecutionAttemptDTO], excluir: str | None = None) -> list[ExecutionAttemptDTO]:
    """As tentativas do modo agente que já passaram do commit e ainda não terminaram (cada job da execução tem a sua)."""
    return [a for a in attempts if a.id != excluir and a.status in {"committed", "preparing", "running"} and a.agent_id
            and a.executor_type != "direct"]


def _current_active_attempt(attempts: list[ExecutionAttemptDTO]) -> ExecutionAttemptDTO | None:
    for attempt in reversed(attempts):
        if attempt.status in ACTIVE_ATTEMPT_STATUSES:
            return attempt
    return None


def _require_execution(executions: ExecutionRepository, execution_id: str) -> ExecutionDTO:
    execution = executions.get(execution_id)
    if execution is None:
        raise ValueError("Execution not found.")
    return execution


def _require_task(tasks: TaskExecutionRepository, task_execution_id: str) -> TaskExecutionDTO:
    task = tasks.get(task_execution_id)
    if task is None:
        raise ValueError("TaskExecution not found.")
    return task


def _require_attempt(attempts: ExecutionAttemptRepository, attempt_id: str) -> ExecutionAttemptDTO:
    attempt = attempts.get(attempt_id)
    if attempt is None:
        raise ValueError("ExecutionAttempt not found.")
    return attempt


def _positive_int(value: Any, default: int) -> int:
    try:
        candidate = int(value)
    except (TypeError, ValueError):
        return default
    return candidate if candidate > 0 else default


def utcnow() -> datetime:
    return datetime.now(UTC)


def _utc_text(value: datetime) -> str:
    value = value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"
