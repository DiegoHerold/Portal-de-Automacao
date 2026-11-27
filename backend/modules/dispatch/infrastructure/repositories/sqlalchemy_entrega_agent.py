"""Leitura do que o Agent busca por HTTPS: a tentativa, a entrada do job e o pacote. Só leitura."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from modules.catalog.infrastructure.orm.models import AutomationPackageRecord
from modules.dispatch.application.use_cases.entrega_agent import PacoteDaTentativa, TentativaDoAgent
from modules.dispatch.infrastructure.repositories.sqlalchemy_job_tokens import itens_registrados
from modules.orchestration.infrastructure.orm.models import ExecutionAttemptRecord, TaskExecutionRecord
from modules.storage.infrastructure.orm.models import StoredObjectRecord


class SqlAlchemyAgentAttemptReader:
    def __init__(self, db: Session) -> None:
        self.db = db

    def tentativa(self, attempt_id: str) -> TentativaDoAgent | None:
        linha = self.db.get(ExecutionAttemptRecord, attempt_id)
        if linha is None:
            return None
        return TentativaDoAgent(id=linha.id, task_execution_id=linha.task_execution_id, status=linha.status,
                                executor_type=linha.executor_type, agent_id=linha.agent_id,
                                agent_instance_id=linha.agent_instance_id, package_id=linha.package_id)

    def entrada(self, task_execution_id: str) -> tuple[dict[str, Any], dict[str, Any], list[tuple[str, str | None]]]:
        tarefa = self.db.get(TaskExecutionRecord, task_execution_id)
        if tarefa is None:
            return {}, {}, []
        return dict(tarefa.parameters or {}), dict(tarefa.input or {}), itens_registrados(self.db, task_execution_id)

    def pacote(self, package_id: str) -> PacoteDaTentativa | None:
        pacote = self.db.get(AutomationPackageRecord, package_id)
        if pacote is None:
            return None
        objeto = self.db.get(StoredObjectRecord, pacote.stored_object_id)
        if objeto is None or objeto.deleted_at is not None:
            return None
        return PacoteDaTentativa(package_id=pacote.id, bucket=objeto.bucket, object_key=objeto.object_key,
                                 sha256=pacote.sha256, size_bytes=pacote.size_bytes)
