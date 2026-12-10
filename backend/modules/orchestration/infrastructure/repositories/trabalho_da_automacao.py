"""O que a Orquestração tem de uma automação: o que está rodando e o que ainda espera.

Usado pelo Catalog ao apagar uma automação. Só a Orquestração mexe nos jobs, nos agendamentos e
nos webhooks: quem apaga chama estes métodos e fecha a transação.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
from modules.orchestration.infrastructure.orm.models import (
    ExecutionAttemptRecord,
    LegacyJobMirrorRecord,
    TaskExecutionRecord,
    TriggerCompatRecord,
    WebhookRecord,
)
from modules.orchestration.scheduling.infrastructure.orm.models import Schedule

# Job que ocupa uma máquina agora: não dá para apagar a automação no meio dele.
RODANDO = ("running", "cancelling")
# Tentativa já oferecida ou aceita por um Agent também conta (as mesmas de uso_da_maquina.ATIVAS).
TENTATIVA_ATIVA = ("offered", "accepted", "committed", "preparing", "running", "cancel_requested")
# Job que ainda não começou, ou perdido esperando uma pessoa decidir: é cancelado ao apagar.
ESPERANDO = ("pending", "ready", "queued", "lost")
# O modo antigo (tabela jobs) ainda existe como espelho: o que roda lá também conta.
LEGADO_RODANDO = ("running", "cancelling", "cancel_requested")


class SqlAlchemyTrabalhoDaAutomacao:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _versoes(self, automation_id: int) -> Any:
        return select(CatalogAutomationVersionRecord.id).where(CatalogAutomationVersionRecord.automation_id == automation_id)

    def rodando(self, automation_id: int) -> int:
        tentativa_ativa = (select(ExecutionAttemptRecord.id)
                           .where(ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id,
                                  ExecutionAttemptRecord.status.in_(TENTATIVA_ATIVA)).exists())
        novos = self.db.scalar(select(func.count()).select_from(TaskExecutionRecord).where(
            TaskExecutionRecord.automation_version_id.in_(self._versoes(automation_id)),
            TaskExecutionRecord.status.in_(RODANDO) | tentativa_ativa)) or 0
        legado = self.db.scalar(select(func.count()).select_from(LegacyJobMirrorRecord).where(
            LegacyJobMirrorRecord.automation_id == automation_id, LegacyJobMirrorRecord.status.in_(LEGADO_RODANDO))) or 0
        return int(novos) + int(legado)

    def esperando(self, automation_id: int) -> list[str]:
        return list(self.db.scalars(select(TaskExecutionRecord.id).where(
            TaskExecutionRecord.automation_version_id.in_(self._versoes(automation_id)),
            TaskExecutionRecord.status.in_(ESPERANDO)).order_by(TaskExecutionRecord.id)).all())

    def desligar_disparos(self, automation_id: int, agora: datetime) -> dict[str, int]:
        """Agendamentos arquivados, webhooks e gatilhos antigos desligados."""
        agendamentos: Any = self.db.execute(
            update(Schedule).where(Schedule.automation_id == automation_id, Schedule.archived_at.is_(None))
            .values(status="archived", is_active=False, archived_at=agora))
        webhooks: Any = self.db.execute(
            update(WebhookRecord).where(WebhookRecord.automation_id == automation_id, WebhookRecord.ativo.is_(True))
            .values(ativo=False, atualizado_em=agora))
        self.db.execute(update(TriggerCompatRecord).where(TriggerCompatRecord.automation_id == automation_id,
                                                          TriggerCompatRecord.is_active.is_(True))
                        .values(is_active=False))
        self.db.flush()
        return {"agendamentos": int(agendamentos.rowcount or 0), "webhooks": int(webhooks.rowcount or 0)}
