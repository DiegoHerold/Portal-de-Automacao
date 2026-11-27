from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from modules.orchestration.domain.errors import InvalidExecutionTransition
from modules.orchestration.domain.states import EXECUTION_ATTEMPT_TRANSITIONS, ExecutionAttemptStatus


@dataclass(frozen=True)
class ExecutionAttempt:
    id: str
    task_execution_id: str
    attempt_number: int
    agent_id: str | None
    agent_instance_id: str | None
    status: ExecutionAttemptStatus
    runtime_version_id: str | None
    package_id: str | None
    offer_id: str | None
    created_at: datetime
    offered_at: datetime | None = None
    accepted_at: datetime | None = None
    committed_at: datetime | None = None
    preparing_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None
    exit_code: int | None = None
    output: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    resource_usage: dict[str, Any] | None = None
    executor_type: str = "agent"
    executor_id: str | None = None
    machine_id: str | None = None

    @classmethod
    def create(
        cls,
        *,
        id: str,
        task_execution_id: str,
        attempt_number: int,
        agent_id: str,
        agent_instance_id: str,
        runtime_version_id: str | None,
        package_id: str | None,
        now: datetime,
        machine_id: str | None = None,
    ) -> "ExecutionAttempt":
        """Tentativa do modo agente. ``machine_id``: a máquina que a fila escolheu (fica gravada para a
        fila, o painel e a trava de tela saberem onde o job está)."""
        if attempt_number <= 0:
            raise ValueError("ExecutionAttempt attempt_number must be positive.")
        if not agent_id or not agent_instance_id:
            raise ValueError("ExecutionAttempt requires an Agent and AgentInstance.")
        return cls(
            id=id,
            task_execution_id=task_execution_id,
            attempt_number=attempt_number,
            agent_id=agent_id,
            agent_instance_id=agent_instance_id,
            status=ExecutionAttemptStatus.CREATED,
            runtime_version_id=runtime_version_id,
            package_id=package_id,
            offer_id=None,
            created_at=now,
            executor_type="agent",
            executor_id=agent_id,
            machine_id=machine_id,
        )

    @classmethod
    def create_direct(
        cls,
        *,
        id: str,
        task_execution_id: str,
        attempt_number: int,
        direct_instance_id: str,
        machine_id: str,
        package_id: str | None,
        now: datetime,
    ) -> "ExecutionAttempt":
        """Tentativa no modo direto (ADR-018): não há oferta, o job vai já reservado
        para a instância direta (commit implícito). Oferta continua exclusiva do Agent."""
        if attempt_number <= 0:
            raise ValueError("ExecutionAttempt attempt_number must be positive.")
        if not direct_instance_id or not machine_id:
            raise ValueError("ExecutionAttempt direta requer a instância direta e a máquina.")
        return cls(
            id=id,
            task_execution_id=task_execution_id,
            attempt_number=attempt_number,
            agent_id=None,
            agent_instance_id=None,
            status=ExecutionAttemptStatus.COMMITTED,
            runtime_version_id=None,
            package_id=package_id,
            offer_id=None,
            created_at=now,
            committed_at=now,
            executor_type="direct",
            executor_id=direct_instance_id,
            machine_id=machine_id,
        )

    def mark_offered(self, offer_id: str, now: datetime) -> "ExecutionAttempt":
        return self._transition(ExecutionAttemptStatus.OFFERED, offer_id=offer_id, offered_at=now)

    def mark_accepted(self, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.ACCEPTED:
            return self
        return self._transition(ExecutionAttemptStatus.ACCEPTED, accepted_at=self.accepted_at or now)

    def mark_rejected(self, code: str, message: str | None, now: datetime) -> "ExecutionAttempt":
        return self._transition(ExecutionAttemptStatus.REJECTED, error_code=code, error_message=message, completed_at=self.completed_at or now)

    def mark_expired(self, now: datetime) -> "ExecutionAttempt":
        return self._transition(ExecutionAttemptStatus.EXPIRED, error_code="OFFER_EXPIRED", completed_at=self.completed_at or now)

    def mark_committed(self, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.COMMITTED:
            return self
        return self._transition(ExecutionAttemptStatus.COMMITTED, committed_at=self.committed_at or now)

    def mark_preparing(self, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.PREPARING:
            return self
        return self._transition(ExecutionAttemptStatus.PREPARING, preparing_at=self.preparing_at or now)

    def mark_running(self, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.RUNNING:
            return self
        if self.status == ExecutionAttemptStatus.COMMITTED:
            return replace(
                self,
                status=ExecutionAttemptStatus.RUNNING,
                preparing_at=self.preparing_at or now,
                started_at=self.started_at or now,
            )
        return self._transition(ExecutionAttemptStatus.RUNNING, started_at=self.started_at or now)

    def mark_cancel_requested(self, *, code: str | None, message: str | None, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.CANCEL_REQUESTED:
            return self
        return self._transition(
            ExecutionAttemptStatus.CANCEL_REQUESTED,
            error_code=code,
            error_message=message,
        )

    def mark_lost(self, *, code: str | None, message: str | None, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.LOST:
            return self
        return self._transition(
            ExecutionAttemptStatus.LOST,
            completed_at=self.completed_at or now,
            error_code=code,
            error_message=message,
        )

    def mark_succeeded(self, *, output: dict[str, Any] | None, result: dict[str, Any] | None, exit_code: int | None, resource_usage: dict[str, Any] | None, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.SUCCEEDED:
            return self
        return self._transition(
            ExecutionAttemptStatus.SUCCEEDED,
            completed_at=self.completed_at or now,
            output=output,
            result=result,
            exit_code=exit_code,
            resource_usage=resource_usage,
            error_code=None,
            error_message=None,
        )

    def mark_failed(self, *, code: str | None, message: str | None, result: dict[str, Any] | None, exit_code: int | None, resource_usage: dict[str, Any] | None, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.FAILED:
            return self
        return self._transition(
            ExecutionAttemptStatus.FAILED,
            completed_at=self.completed_at or now,
            error_code=code,
            error_message=message,
            result=result,
            exit_code=exit_code,
            resource_usage=resource_usage,
        )

    def mark_cancelled(self, *, code: str | None, message: str | None, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.CANCELLED:
            return self
        return self._transition(
            ExecutionAttemptStatus.CANCELLED,
            completed_at=self.completed_at or now,
            error_code=code,
            error_message=message,
        )

    def mark_timed_out(self, *, code: str | None, message: str | None, now: datetime) -> "ExecutionAttempt":
        if self.status == ExecutionAttemptStatus.TIMED_OUT:
            return self
        return self._transition(
            ExecutionAttemptStatus.TIMED_OUT,
            completed_at=self.completed_at or now,
            error_code=code,
            error_message=message,
        )

    def _transition(self, status: ExecutionAttemptStatus, **changes: Any) -> "ExecutionAttempt":
        if status not in EXECUTION_ATTEMPT_TRANSITIONS.get(self.status, set()):
            raise InvalidExecutionTransition(f"ExecutionAttempt cannot transition from {self.status} to {status}.")
        return replace(self, status=status, **changes)
