from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from modules.orchestration.application.dto import (
    AgentSelectionRequestDTO,
    AutomationVersionSnapshotDTO,
    CreateAutomationExecutionCommand,
    ExecutionAttemptDTO,
    ExecutionDTO,
    ExecutionDetailsDTO,
    ExecutionSummaryDTO,
    TaskExecutionDTO,
)
from modules.orchestration.application.ports import (
    AgentCommandPort,
    AgentSelectionPort,
    AutomationVersionReader,
    ExecutionAttemptRepository,
    ExecutionOfferRepository,
    ExecutionRepository,
    OfferReservationPort,
    OutboxPort,
    TaskExecutionRepository,
    TransactionManager,
)
from modules.orchestration.domain.errors import (
    AutomationVersionNotExecutable,
    ExecutionNotFound,
    ExecutionSecurityError,
    IdempotencyConflict,
)
from modules.orchestration.domain.execution import Execution
from modules.orchestration.domain.execution_attempt import ExecutionAttempt
from modules.orchestration.domain.policies import calculate_execution_status, calculate_task_execution_status
from modules.orchestration.domain.states import ExecutionAttemptStatus, ExecutionOrigin, ExecutionStatus, TaskExecutionStatus
from modules.orchestration.domain.task_execution import TaskExecution
from modules.shared.application.idempotency import IdempotencyRecord, IdempotencyReplayStatus
from modules.governance.domain.audit import AuditEvent


class CreateAutomationExecution:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        automation_versions: AutomationVersionReader,
        agent_selection: AgentSelectionPort,
        commands: AgentCommandPort,
        outbox: OutboxPort,
        audit_repo,
        idempotency,
        transaction: TransactionManager,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.offers = offers
        self.automation_versions = automation_versions
        self.agent_selection = agent_selection
        self.commands = commands
        self.outbox = outbox
        self.audit = audit_repo
        self.idempotency = idempotency
        self.transaction = transaction

    def execute(self, command: CreateAutomationExecutionCommand) -> ExecutionDetailsDTO:
        try:
            self._reserve_idempotency(command)
        except _IdempotencyReplay as replay:
            return GetExecutionDetails(
                self.executions,
                self.tasks,
                self.attempts,
                self.offers,
                self.automation_versions,
                self.agent_selection,
            ).execute(replay.resource_id)
        version = self.automation_versions.get_published_snapshot(command.automation_version_id)
        if version is None:
            self.transaction.rollback()
            raise AutomationVersionNotExecutable("AutomationVersion must exist, be published, and have published package/runtime.")
        if version.externa:
            self.transaction.rollback()
            raise AutomationVersionNotExecutable("Automação externa entra só pela fila e roda na instância direta dela.")
        if len(str(command.parameters).encode("utf-8")) > 64 * 1024:
            self.transaction.rollback()
            raise ValueError("Execution parameters payload is too large.")

        now = utcnow()
        execution = Execution.create(
            id=new_id("exe"),
            origin=ExecutionOrigin(command.origin),
            requested_by=command.actor.actor_id,
            organization_id=command.organization_id,
            input={"automation_version_id": version.automation_version_id, "parameters": command.parameters},
            correlation_id=command.correlation_id,
            idempotency_key=command.idempotency_key,
            now=now,
        ).mark_pending()
        execution_dto = self.executions.add(_execution_to_dto(execution))

        task = TaskExecution.create(
            id=new_id("task"),
            execution_id=execution.id,
            automation_version_id=version.automation_version_id,
            priority=command.priority,
            parameters=command.parameters,
            input={"parameters": command.parameters},
            timeout_seconds=version.timeout_seconds,
            requirements_snapshot=_requirements_snapshot(version, execution.id, command.priority, command.agent_id),
            retry_policy=_retry_policy(version),
            timeout_policy=version.timeout_policy or _default_timeout_policy(version.timeout_seconds),
            now=now,
        ).mark_ready(now).mark_queued(now)
        task_dto = self.tasks.add(_task_to_dto(task))

        self.outbox.append_event("execution.created", "execution", execution.id, {"execution_id": execution.id}, execution.correlation_id)
        self.outbox.append_event("task_execution.ready", "task_execution", task.id, {"task_execution_id": task.id}, execution.correlation_id)
        self.outbox.append_event("task_execution.queued", "task_execution", task.id, {"task_execution_id": task.id}, execution.correlation_id)
        _audit(self.audit, command.actor, "execution.created", "execution", execution.id, after={"automation_version_id": version.automation_version_id})
        if command.agent_id:
            _audit(self.audit, command.actor, "execution.preferred_agent_requested", "agent", command.agent_id, after={"execution_id": execution.id})

        details = ExecutionDetailsDTO(
            execution=execution_dto,
            tasks=[task_dto],
            attempts=[],
            current_attempt=None,
            current_offer=None,
            agent=self.agent_selection.get_agent_summary(command.agent_id) if command.agent_id else None,
            automation_version=version,
        )
        if command.idempotency_key:
            self.idempotency.save_response("execution.create", command.idempotency_key, 201, details.to_payload(), execution.id)
        self.transaction.commit()
        return details

    def _reserve_idempotency(self, command: CreateAutomationExecutionCommand) -> None:
        if not command.idempotency_key:
            return
        request_hash = command.request_hash or ""
        status = self.idempotency.reserve(
            IdempotencyRecord(
                key=command.idempotency_key,
                scope="execution.create",
                request_hash=request_hash,
                expires_at=utcnow() + timedelta(hours=24),
            )
        )
        if status == IdempotencyReplayStatus.CONFLICT:
            self.transaction.rollback()
            raise IdempotencyConflict("Idempotency-Key was already used with a different payload.")
        if status == IdempotencyReplayStatus.REPLAY:
            record = self.idempotency.get("execution.create", command.idempotency_key)
            resource_id = record.resource_id if record else None
            if resource_id:
                self.transaction.rollback()
                raise _IdempotencyReplay(resource_id)
            self.transaction.rollback()
            raise IdempotencyConflict("Idempotency-Key replay is still pending.")


class GetExecution:
    def __init__(self, executions: ExecutionRepository) -> None:
        self.executions = executions

    def execute(self, execution_id: str) -> ExecutionDTO:
        execution = self.executions.get(execution_id)
        if execution is None:
            raise ExecutionNotFound("Execution not found.")
        return execution


class ListExecutions:
    def __init__(self, executions: ExecutionRepository) -> None:
        self.executions = executions

    def execute(self, limit: int = 100, offset: int = 0) -> list[ExecutionDTO]:
        return self.executions.list(limit=limit, offset=offset)


class ListExecutionSummaries:
    """Enriched list for UI consumption (automation name, priority, assigned
    Agent) — replaces the legacy Job list mirror without introducing a new
    queue/ETA engine: estimativas that the old JobEnrichmentService already
    stopped computing (always None) stay out of this response too."""

    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        automation_versions: AutomationVersionReader,
        agent_selection: AgentSelectionPort,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.automation_versions = automation_versions
        self.agent_selection = agent_selection

    def execute(self, limit: int = 100, offset: int = 0) -> list[ExecutionSummaryDTO]:
        executions = self.executions.list(limit=limit, offset=offset)
        summaries: list[ExecutionSummaryDTO] = []
        for execution in executions:
            tasks = self.tasks.list_for_execution(execution.id)
            first_task = tasks[0] if tasks else None
            version = (
                self.automation_versions.get_published_snapshot(first_task.automation_version_id)
                if first_task
                else None
            )
            agent_id: str | None = None
            agent_name: str | None = None
            worker_id: int | None = None
            if first_task:
                attempts = self.attempts.list_for_execution(execution.id)
                current_attempt = attempts[-1] if attempts else None
                if current_attempt and current_attempt.agent_id:  # modo direto: sem Agent
                    summary = self.agent_selection.get_agent_summary(current_attempt.agent_id)
                    if summary:
                        agent_id = summary.get("id")
                        agent_name = summary.get("name")
                        worker_id = summary.get("worker_id")
            summaries.append(
                ExecutionSummaryDTO(
                    execution=execution,
                    automation_id=version.automation_id if version else None,
                    automation_name=version.automation_name if version else None,
                    priority=first_task.priority if first_task else None,
                    agent_id=agent_id,
                    agent_name=agent_name,
                    worker_id=worker_id,
                )
            )
        return summaries


class GetExecutionDetails:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        automation_versions: AutomationVersionReader,
        agent_selection: AgentSelectionPort,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.offers = offers
        self.automation_versions = automation_versions
        self.agent_selection = agent_selection

    def execute(self, execution_id: str) -> ExecutionDetailsDTO:
        execution = self.executions.get(execution_id)
        if execution is None:
            raise ExecutionNotFound("Execution not found.")
        tasks = self.tasks.list_for_execution(execution_id)
        attempts = self.attempts.list_for_execution(execution_id)
        current_attempt = attempts[-1] if attempts else None
        current_offer = self.offers.current_for_execution(execution_id) if current_attempt else None
        version = self.automation_versions.get_published_snapshot(tasks[0].automation_version_id) if tasks else None
        agent = self.agent_selection.get_agent_summary(current_attempt.agent_id) if current_attempt and current_attempt.agent_id else None
        return ExecutionDetailsDTO(
            execution=execution,
            tasks=tasks,
            attempts=attempts,
            current_attempt=current_attempt,
            current_offer=current_offer,
            agent=agent,
            automation_version=version,
        )


class SelectInitialAgent:
    def __init__(self, agent_selection: AgentSelectionPort) -> None:
        self.agent_selection = agent_selection

    def execute(self, request: AgentSelectionRequestDTO):
        return self.agent_selection.select(request)


class CreateTaskExecution:
    def __init__(self, tasks: TaskExecutionRepository) -> None:
        self.tasks = tasks

    def execute(self, task: TaskExecutionDTO) -> TaskExecutionDTO:
        return self.tasks.add(task)


class MarkTaskReady:
    def __init__(self, tasks: TaskExecutionRepository) -> None:
        self.tasks = tasks

    def execute(self, task_execution_id: str) -> TaskExecutionDTO:
        task = _require_task(self.tasks, task_execution_id)
        return self.tasks.save(_task_to_dto(_task_from_dto(task).mark_ready(utcnow())))


class QueueTaskExecution:
    def __init__(self, tasks: TaskExecutionRepository) -> None:
        self.tasks = tasks

    def execute(self, task_execution_id: str) -> TaskExecutionDTO:
        task = _require_task(self.tasks, task_execution_id)
        return self.tasks.save(_task_to_dto(_task_from_dto(task).mark_queued(utcnow())))


class CreateExecutionAttempt:
    def __init__(self, attempts: ExecutionAttemptRepository) -> None:
        self.attempts = attempts

    def execute(self, attempt: ExecutionAttemptDTO) -> ExecutionAttemptDTO:
        return self.attempts.add(attempt)


class GetExecutionAttempt:
    def __init__(self, attempts: ExecutionAttemptRepository) -> None:
        self.attempts = attempts

    def execute(self, execution_attempt_id: str) -> ExecutionAttemptDTO:
        attempt = self.attempts.get(execution_attempt_id)
        if attempt is None:
            raise ExecutionNotFound("ExecutionAttempt not found.")
        return attempt


class ListExecutionAttempts:
    def __init__(self, attempts: ExecutionAttemptRepository) -> None:
        self.attempts = attempts

    def execute(self, execution_id: str) -> list[ExecutionAttemptDTO]:
        return self.attempts.list_for_execution(execution_id)


class HandleExecutionStarted:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.offers = offers
        self.reservations = reservations
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, *, attempt_id: str, offer_id: str | None, agent_id: str, agent_instance_id: str, started_at: Any = None) -> ExecutionDetailsDTO:
        """A automação começou no Agent. Job e execução mudam por ``replace`` (como no modo direto):
        a execução da fila nasce ``queued`` e tem origens que o domínio antigo não conhece."""
        attempt_dto = _require_attempt(self.attempts, attempt_id)
        if attempt_dto.agent_id != agent_id or attempt_dto.agent_instance_id != agent_instance_id:
            self.transaction.rollback()
            raise ExecutionSecurityError("ExecutionAttempt belongs to another Agent or AgentInstance.")
        task_dto = _require_task(self.tasks, attempt_dto.task_execution_id)
        execution_dto = _require_execution(self.executions, task_dto.execution_id)
        if offer_id and attempt_dto.offer_id != offer_id:
            self.transaction.rollback()
            raise ExecutionSecurityError("Started offer does not match the attempt.")
        now = parse_datetime(started_at, utcnow())
        if attempt_dto.status != ExecutionAttemptStatus.RUNNING.value:
            attempt = _attempt_from_dto(attempt_dto).mark_running(now)
            attempt_dto = self.attempts.save(_attempt_to_dto(attempt))
        if task_dto.status in TASK_WAITING_TO_RUN:
            from modules.dispatch.domain.fila import sem_a_espera

            task_dto = self.tasks.save(replace(task_dto, status=TaskExecutionStatus.RUNNING.value,
                                               started_at=task_dto.started_at or now,
                                               requirements_snapshot=sem_a_espera(task_dto.requirements_snapshot)))
        if execution_dto.status in EXECUTION_WAITING_TO_RUN:
            execution_dto = self.executions.save(replace(execution_dto, status=ExecutionStatus.RUNNING.value,
                                                         started_at=execution_dto.started_at or now))
        if attempt_dto.offer_id:
            self.reservations.convert_for_offer(attempt_dto.offer_id, now)
        self.outbox.append_event("execution.started", "execution", execution_dto.id, {"execution_id": execution_dto.id, "execution_attempt_id": attempt_dto.id})
        self.transaction.commit()
        return ExecutionDetailsDTO(
            execution=execution_dto,
            tasks=[task_dto],
            attempts=[attempt_dto],
            current_attempt=attempt_dto,
            current_offer=self.offers.current_for_attempt(attempt_dto.id),
            agent=None,
            automation_version=None,
        )


class HandleExecutionCompleted:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        automation_versions: AutomationVersionReader,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.handler = _TerminalExecutionHandler(executions, tasks, attempts, offers, reservations, automation_versions, outbox, transaction)

    def execute(self, *, attempt_id: str, agent_id: str, agent_instance_id: str, payload: dict[str, Any]) -> ExecutionDetailsDTO:
        return self.handler.execute("completed", attempt_id=attempt_id, agent_id=agent_id, agent_instance_id=agent_instance_id, payload=payload)


class HandleExecutionFailed:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        automation_versions: AutomationVersionReader,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.handler = _TerminalExecutionHandler(executions, tasks, attempts, offers, reservations, automation_versions, outbox, transaction)

    def execute(self, *, attempt_id: str, agent_id: str, agent_instance_id: str, payload: dict[str, Any]) -> ExecutionDetailsDTO:
        return self.handler.execute("failed", attempt_id=attempt_id, agent_id=agent_id, agent_instance_id=agent_instance_id, payload=payload)


class HandleExecutionCancelled:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        automation_versions: AutomationVersionReader,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.handler = _TerminalExecutionHandler(executions, tasks, attempts, offers, reservations, automation_versions, outbox, transaction)

    def execute(self, *, attempt_id: str, agent_id: str, agent_instance_id: str, payload: dict[str, Any]) -> ExecutionDetailsDTO:
        return self.handler.execute("cancelled", attempt_id=attempt_id, agent_id=agent_id, agent_instance_id=agent_instance_id, payload=payload)


class HandleExecutionTimedOut:
    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        automation_versions: AutomationVersionReader,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.handler = _TerminalExecutionHandler(executions, tasks, attempts, offers, reservations, automation_versions, outbox, transaction)

    def execute(self, *, attempt_id: str, agent_id: str, agent_instance_id: str, payload: dict[str, Any]) -> ExecutionDetailsDTO:
        return self.handler.execute("timed_out", attempt_id=attempt_id, agent_id=agent_id, agent_instance_id=agent_instance_id, payload=payload)


class _TerminalExecutionHandler:
    """Fim da tentativa no Agent (``execution.completed|failed|cancelled|timed_out``).

    O fim é o mesmo do modo direto (``conclusao.concluir_tentativa``): a situação que a automação
    declarou em ``result.situacao`` vale mais que o tipo da mensagem (ok e atenção concluem, erro
    falha, interrompida cancela); sem situação, vale o tipo. O job fecha e a execução só fecha quando
    o último job terminou. Falha do Agent ou do processo (``failed``/``timed_out`` sem situação) pode
    voltar para a fila pela política de repetição da versão. Travas, reservas e lease: quem chama
    (gateway) solta com ``ReleaseAttemptDispatchResources``.
    """

    STATUS_DO_TIPO = {"completed": "succeeded", "failed": "failed", "cancelled": "cancelled", "timed_out": "timed_out"}
    CODIGO_DO_TIPO = {"completed": None, "failed": "EXECUTION_FAILED", "cancelled": "EXECUTION_CANCELLED",
                      "timed_out": "EXECUTION_TIMED_OUT"}
    EVENTO_DO_STATUS = {"succeeded": "execution.completed", "failed": "execution.failed",
                        "cancelled": "execution.cancelled", "timed_out": "execution.timed_out"}

    def __init__(
        self,
        executions: ExecutionRepository,
        tasks: TaskExecutionRepository,
        attempts: ExecutionAttemptRepository,
        offers: ExecutionOfferRepository,
        reservations: OfferReservationPort,
        automation_versions: AutomationVersionReader,
        outbox: OutboxPort,
        transaction: TransactionManager,
    ) -> None:
        self.executions = executions
        self.tasks = tasks
        self.attempts = attempts
        self.offers = offers
        self.reservations = reservations
        self.automation_versions = automation_versions
        self.outbox = outbox
        self.transaction = transaction

    def execute(self, terminal: str, *, attempt_id: str, agent_id: str, agent_instance_id: str, payload: dict[str, Any]) -> ExecutionDetailsDTO:
        from modules.dispatch.domain.fila import requisitos_sem_destino
        from modules.orchestration.application.use_cases.conclusao import SITUACAO_PARA_STATUS, concluir_tentativa

        attempt_dto = _require_attempt(self.attempts, attempt_id)
        if attempt_dto.agent_id != agent_id or attempt_dto.agent_instance_id != agent_instance_id:
            self.transaction.rollback()
            raise ExecutionSecurityError("ExecutionAttempt belongs to another Agent or AgentInstance.")
        task_dto = _require_task(self.tasks, attempt_dto.task_execution_id)
        execution_dto = _require_execution(self.executions, task_dto.execution_id)

        result = dict(payload.get("result")) if isinstance(payload.get("result"), dict) else {}
        situacao = result.get("situacao")
        status = SITUACAO_PARA_STATUS.get(situacao) if situacao else self.STATUS_DO_TIPO[terminal]
        status = status or "failed"
        parada_local = payload.get("parada_local") if terminal == "cancelled" else None
        if attempt_dto.status in TERMINAL_ATTEMPT_STATUSES:
            if parada_local or attempt_dto.status == status or (attempt_dto.result or {}).get("terminal") == terminal:
                self.transaction.commit()  # repetição do mesmo fim
                return self._details(execution_dto, task_dto, attempt_dto)
            self.transaction.rollback()
            raise ExecutionSecurityError("ExecutionAttempt is already terminal with a different status.")

        now = parse_datetime(payload.get("occurred_at"), utcnow())
        error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
        output = payload.get("output") if isinstance(payload.get("output"), dict) else {}
        exit_code = _int_or_none(payload.get("exit_code"))
        resource_usage = payload.get("resource_usage") if isinstance(payload.get("resource_usage"), dict) else None
        code = str(error.get("code")) if error.get("code") else self.CODIGO_DO_TIPO[terminal]
        message = str(error.get("message")) if error.get("message") else (result.get("resumo") or None)
        result = {**result, "terminal": terminal}
        if parada_local:
            result["parada_local"] = parada_local
        if error:
            result["error"] = {"code": error.get("code"), "message": error.get("message"), "details": error.get("details") or {}}

        if terminal == "completed" and status == "succeeded":
            validation = _validate_output(output, self.automation_versions.get_published_snapshot(task_dto.automation_version_id))
            result["output_validation"] = validation
            if validation.get("valid") is False:
                status, code = "failed", "OUTPUT_SCHEMA_INVALID"
                message = validation.get("error") or "Output schema validation failed."

        attempt_fields = {"error_code": code if status != "succeeded" else None, "exit_code": exit_code,
                          "output": output, "result": result, "resource_usage": resource_usage}
        retry = (_terminal_retry_decision(task_dto, attempt_dto, reason="timeout" if terminal == "timed_out" else "failed",
                                          error_code=code)
                 if terminal in ("failed", "timed_out") and not situacao else {"retry": False})
        if retry.get("retry"):
            # Falha do Agent ou do processo: a tentativa fecha e o job volta para a fila depois da espera.
            available_at = now + timedelta(seconds=int(retry["delay_seconds"]))
            attempt_dto = self.attempts.save(replace(attempt_dto, status=status, completed_at=now, error_message=message,
                                                     **attempt_fields))
            failure = {"code": "RETRY_SCHEDULED", "source_attempt_id": attempt_dto.id, "error_code": code}
            if task_dto.enqueue_batch_id:
                task_dto = self.tasks.save(replace(task_dto, status=TaskExecutionStatus.QUEUED.value, available_at=available_at,
                                                   next_scheduling_attempt_at=None, last_scheduling_failure=failure,
                                                   requirements_snapshot=requisitos_sem_destino(task_dto.requirements_snapshot)))
            else:
                task_dto = self.tasks.save(replace(task_dto, status=TaskExecutionStatus.READY.value, available_at=available_at,
                                                   next_scheduling_attempt_at=available_at, last_scheduling_failure=failure))
                execution_dto = self.executions.save(replace(execution_dto, status=ExecutionStatus.PENDING.value, failure_summary=None))
            self.outbox.append_event("execution.retry_scheduled", "task_execution", task_dto.id, {"task_execution_id": task_dto.id, "source_attempt_id": attempt_dto.id, "available_at": available_at.isoformat()})
            self.transaction.commit()
            return self._details(execution_dto, task_dto, attempt_dto)

        task_dto = concluir_tentativa(self.executions, self.tasks, self.attempts, None, attempt_dto, status=status,
                                      resumo=message, at=now, campos_da_tentativa=attempt_fields) or task_dto
        attempt_dto = self.attempts.get(attempt_dto.id) or attempt_dto
        execution_dto = self.executions.get(execution_dto.id) or execution_dto
        if execution_dto.status in TERMINAL_EXECUTION_STATUSES and len(self.tasks.list_for_execution(execution_dto.id)) == 1:
            # Execução de um job só (o pedido antigo, POST /executions): guarda o resultado e o motivo, como antes.
            execution_dto = self.executions.save(replace(execution_dto, result=result,
                                                         failure_summary=task_dto.failure_summary))
        if attempt_dto.offer_id:
            self.reservations.release_for_offer(attempt_dto.offer_id, now)
        self.outbox.append_event(self.EVENTO_DO_STATUS.get(status, "execution.failed"), "execution", execution_dto.id, {"execution_id": execution_dto.id, "execution_attempt_id": attempt_dto.id}, execution_dto.correlation_id)
        self.transaction.commit()
        return self._details(execution_dto, task_dto, attempt_dto)

    def _details(self, execution_dto: ExecutionDTO, task_dto: TaskExecutionDTO, attempt_dto: ExecutionAttemptDTO) -> ExecutionDetailsDTO:
        return ExecutionDetailsDTO(
            execution=execution_dto,
            tasks=[task_dto],
            attempts=[attempt_dto],
            current_attempt=attempt_dto,
            current_offer=self.offers.current_for_attempt(attempt_dto.id),
            agent=None,
            automation_version=None,
        )


class CalculateExecutionStatus:
    def execute(self, task_statuses: list[str]) -> str:
        return calculate_execution_status([TaskExecutionStatus(status) for status in task_statuses]).value


class CalculateTaskExecutionStatus:
    def execute(self, attempt_running: bool, current_status: str) -> str:
        return calculate_task_execution_status(attempt_running, TaskExecutionStatus(current_status)).value


# Estados de onde o job e a execução passam a "running" quando a automação começa no Agent.
TASK_WAITING_TO_RUN = {"pending", "ready", "queued"}
EXECUTION_WAITING_TO_RUN = {"created", "pending", "queued"}
TERMINAL_ATTEMPT_STATUSES = {"succeeded", "failed", "cancelled", "timed_out", "lost", "rejected", "expired"}
TERMINAL_EXECUTION_STATUSES = {"succeeded", "partially_succeeded", "failed", "cancelled", "timed_out"}


class _IdempotencyReplay(Exception):
    def __init__(self, resource_id: str) -> None:
        super().__init__(resource_id)
        self.resource_id = resource_id


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def utcnow() -> datetime:
    return datetime.now(UTC)


def parse_datetime(value: Any, default: datetime) -> datetime:
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        try:
            return _em_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            return default
    return default


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _terminal_retry_decision(task: TaskExecutionDTO, attempt: ExecutionAttemptDTO, *, reason: str, error_code: str | None) -> dict[str, Any]:
    policy = task.retry_policy or {}
    max_attempts = _positive_int(policy.get("max_attempts"), _positive_int(policy.get("max_retries"), 0) + 1)
    if attempt.attempt_number >= max_attempts:
        return {"retry": False, "reason": "max_attempts_reached"}
    if reason == "timeout" and not bool(policy.get("retry_on_timeout", False)):
        return {"retry": False, "reason": "retry_on_timeout_disabled"}
    non_retryable = set(policy.get("non_retryable_error_codes") or [])
    if error_code and error_code in non_retryable:
        return {"retry": False, "reason": "non_retryable_error_code"}
    retryable = set(policy.get("retryable_error_codes") or [])
    if retryable and error_code and error_code not in retryable and reason != "timeout":
        return {"retry": False, "reason": "error_code_not_retryable"}
    initial = _positive_int(policy.get("initial_delay_seconds"), 5)
    max_delay = _positive_int(policy.get("max_delay_seconds"), 300)
    multiplier = policy.get("backoff_multiplier") if isinstance(policy.get("backoff_multiplier"), (int, float)) else 2
    delay = min(max_delay, int(initial * (float(multiplier) ** max(attempt.attempt_number - 1, 0))))
    return {"retry": True, "delay_seconds": delay}


def _positive_int(value: Any, default: int) -> int:
    try:
        candidate = int(value)
    except (TypeError, ValueError):
        return default
    return candidate if candidate > 0 else default


def _validate_output(output: dict[str, Any], version: AutomationVersionSnapshotDTO | None) -> dict[str, Any]:
    schema = None
    if version and isinstance(version.manifest, dict):
        if isinstance(version.manifest.get("output_schema"), dict):
            schema = version.manifest["output_schema"]
        schemas = version.manifest.get("schemas")
        if schema is None and isinstance(schemas, dict) and isinstance(schemas.get("output"), dict):
            schema = schemas["output"]
    if schema is None:
        return {"validated": False, "valid": True, "reason": "no_inline_output_schema"}
    error = _validate_simple_json_schema(output, schema)
    if error:
        return {"validated": True, "valid": False, "error": error}
    return {"validated": True, "valid": True}


def _validate_simple_json_schema(value: dict[str, Any], schema: dict[str, Any]) -> str | None:
    expected_type = schema.get("type")
    if expected_type and expected_type != "object":
        return "Only inline object output schemas are supported in this execution path."
    if not isinstance(value, dict):
        return "Output must be an object."
    required = schema.get("required") or []
    for field in required:
        if field not in value:
            return f"Output is missing required field: {field}."
    properties = schema.get("properties") or {}
    for field, field_schema in properties.items():
        if field not in value or not isinstance(field_schema, dict):
            continue
        error = _validate_simple_json_field(field, value[field], field_schema)
        if error:
            return error
    return None


def _validate_simple_json_field(field: str, value: Any, schema: dict[str, Any]) -> str | None:
    expected = schema.get("type")
    if expected is None:
        return None
    if expected == "string" and not isinstance(value, str):
        return f"Output field {field} must be string."
    if expected == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
        return f"Output field {field} must be number."
    if expected == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
        return f"Output field {field} must be integer."
    if expected == "boolean" and not isinstance(value, bool):
        return f"Output field {field} must be boolean."
    if expected == "object" and not isinstance(value, dict):
        return f"Output field {field} must be object."
    if expected == "array" and not isinstance(value, list):
        return f"Output field {field} must be array."
    return None


def _requirements_snapshot(version: AutomationVersionSnapshotDTO, execution_id: str, priority: int, preferred_agent_id: str | None) -> dict[str, Any]:
    return {
        "automation_version_id": version.automation_version_id,
        "runtime_version_id": version.runtime_version_id,
        "package_id": version.package_id,
        "execution_id": execution_id,
        "execution_mode": version.execution_mode,
        "required_capabilities": version.required_capabilities,
        "resource_requirements": version.resources,
        "exclusive_resources": version.exclusive_resources,
        "timeout_policy": version.timeout_policy or _default_timeout_policy(version.timeout_seconds),
        "retry_policy": _retry_policy(version),
        "priority": priority,
        "preferred_agent_id": preferred_agent_id,
        "runtime": {"id": version.runtime_id, "version": version.runtime_version},
        "package": {
            "id": version.package_id,
            "sha256": version.package_sha256,
            "size_bytes": version.package_size_bytes,
        },
        "required_pools": version.required_pools,
        "manifest_content_hash": version.manifest.get("content_hash") if isinstance(version.manifest, dict) else None,
        "externa": version.externa,
        **({"local": True} if getattr(version, "local", False) else {}),
        **({"pasta_assinada": True} if getattr(version, "pasta_assinada", False) else {}),
    }


def _retry_policy(version: AutomationVersionSnapshotDTO) -> dict[str, Any]:
    """Política da versão, sempre com o modo de execução e o "seguro repetir" do manifesto:
    automação de tela só repete sozinha se declarar que é seguro."""
    execucao = (version.manifest or {}).get("execution") if isinstance(version.manifest, dict) else {}
    execucao = execucao if isinstance(execucao, dict) else {}
    return {**(version.retry_policy or _default_retry_policy()), "execution_mode": version.execution_mode,
            "safe_to_retry": bool(execucao.get("safe_to_retry", False)),
            "central_state": bool(execucao.get("central_state", False))}


def _default_retry_policy() -> dict[str, Any]:
    return {
        "max_attempts": 1,
        "initial_delay_seconds": 5,
        "max_delay_seconds": 300,
        "backoff_multiplier": 2,
        "retryable_error_codes": [],
        "non_retryable_error_codes": [],
        "retry_on_lost": False,
        "retry_on_timeout": False,
        "retry_on_agent_rejection": True,
    }


def _default_timeout_policy(timeout_seconds: int) -> dict[str, Any]:
    return {
        "queue_timeout_seconds": 300,
        "offer_timeout_seconds": 60,
        "preparation_timeout_seconds": 300,
        "execution_timeout_seconds": timeout_seconds,
        "graceful_cancel_seconds": 30,
        "force_cancel_seconds": 120,
        "lease_duration_seconds": 600,
        "lease_grace_seconds": 60,
    }


def _audit(audit_repo, actor, action: str, resource_type: str, resource_id: str, after: dict[str, Any] | None = None) -> None:
    if audit_repo is None:
        return
    audit_repo.append(
        AuditEvent(
            id=str(uuid4()),
            actor_type=actor.actor_type,
            actor_id=actor.actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            after=after,
            metadata={"actor_email": actor.actor_email} if actor.actor_email else {},
            ip=actor.ip,
            user_agent=actor.user_agent,
            occurred_at=utcnow(),
        )
    )


def _require_execution(executions: ExecutionRepository, execution_id: str) -> ExecutionDTO:
    execution = executions.get(execution_id)
    if execution is None:
        raise ExecutionNotFound("Execution not found.")
    return execution


def _require_task(tasks: TaskExecutionRepository, task_execution_id: str) -> TaskExecutionDTO:
    task = tasks.get(task_execution_id)
    if task is None:
        raise ExecutionNotFound("TaskExecution not found.")
    return task


def _require_attempt(attempts: ExecutionAttemptRepository, attempt_id: str) -> ExecutionAttemptDTO:
    attempt = attempts.get(attempt_id)
    if attempt is None:
        raise ExecutionNotFound("ExecutionAttempt not found.")
    return attempt


def _execution_to_dto(execution: Execution) -> ExecutionDTO:
    return ExecutionDTO(
        id=execution.id,
        type=execution.type.value,
        origin=execution.origin.value,
        status=execution.status.value,
        requested_by=execution.requested_by,
        organization_id=execution.organization_id,
        input=execution.input,
        result=execution.result,
        correlation_id=execution.correlation_id,
        idempotency_key=execution.idempotency_key,
        created_at=execution.created_at,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        failure_summary=execution.failure_summary,
    )


def _task_to_dto(task: TaskExecution) -> TaskExecutionDTO:
    return TaskExecutionDTO(
        id=task.id,
        execution_id=task.execution_id,
        automation_version_id=task.automation_version_id,
        status=task.status.value,
        priority=task.priority,
        parameters=task.parameters,
        input=task.input,
        result=task.result,
        retry_policy=task.retry_policy,
        timeout_policy=task.timeout_policy,
        created_at=task.created_at,
        ready_at=task.ready_at,
        queued_at=task.queued_at,
        started_at=task.started_at,
        completed_at=task.completed_at,
        current_attempt_number=task.current_attempt_number,
        failure_summary=task.failure_summary,
        requirements_snapshot=task.requirements_snapshot,
        available_at=task.available_at,
        scheduling_attempts=task.scheduling_attempts,
        last_scheduling_attempt_at=task.last_scheduling_attempt_at,
        next_scheduling_attempt_at=task.next_scheduling_attempt_at,
        last_scheduling_failure=task.last_scheduling_failure,
    )


def _task_from_dto(dto: TaskExecutionDTO) -> TaskExecution:
    return TaskExecution(
        id=dto.id,
        execution_id=dto.execution_id,
        automation_version_id=dto.automation_version_id,
        status=TaskExecutionStatus(dto.status),
        priority=dto.priority,
        parameters=dto.parameters,
        input=dto.input,
        result=dto.result,
        retry_policy=dto.retry_policy,
        timeout_policy=dto.timeout_policy,
        created_at=dto.created_at,
        ready_at=dto.ready_at,
        queued_at=dto.queued_at,
        started_at=dto.started_at,
        completed_at=dto.completed_at,
        current_attempt_number=dto.current_attempt_number,
        failure_summary=dto.failure_summary,
        requirements_snapshot=dto.requirements_snapshot,
        available_at=dto.available_at,
        scheduling_attempts=dto.scheduling_attempts,
        last_scheduling_attempt_at=dto.last_scheduling_attempt_at,
        next_scheduling_attempt_at=dto.next_scheduling_attempt_at,
        last_scheduling_failure=dto.last_scheduling_failure,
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


def _attempt_from_dto(dto: ExecutionAttemptDTO) -> ExecutionAttempt:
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


def _em_utc(valor: datetime) -> datetime:
    """Texto sem fuso é UTC; com fuso, convertido para UTC (o banco guarda timestamptz)."""
    return valor.astimezone(UTC) if valor.tzinfo is not None else valor.replace(tzinfo=UTC)
