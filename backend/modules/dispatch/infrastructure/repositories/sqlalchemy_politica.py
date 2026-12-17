"""As máquinas de cada automação, em ordem de preferência, e o modo quando a preferencial está indisponível
(Técnico › Como roda, 17/12/2026; ADR-079). Tabelas do Dispatch: ``despacho_automacoes`` e ``despacho_maquinas``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from modules.dispatch.infrastructure.orm.models import MaquinaDoDespachoRecord, PoliticaDeDespachoRecord

MODOS = ("proxima", "aguardar")
MAXIMO_DE_MAQUINAS = 50


class SqlAlchemyPoliticaDeDespacho:
    def __init__(self, db: Session) -> None:
        self.db = db

    def modo(self, automation_id: int) -> str:
        valor = self.db.scalar(select(PoliticaDeDespachoRecord.quando_indisponivel)
                               .where(PoliticaDeDespachoRecord.automation_id == automation_id))
        return valor or "proxima"

    def linhas(self, automation_id: int) -> list[dict[str, Any]]:
        """As máquinas gravadas, na ordem (habilitadas e desabilitadas)."""
        return [{"id": m.machine_id, "ordem": m.ordem, "habilitada": bool(m.habilitada)} for m in self.db.scalars(
            select(MaquinaDoDespachoRecord).where(MaquinaDoDespachoRecord.automation_id == automation_id)
            .order_by(MaquinaDoDespachoRecord.ordem, MaquinaDoDespachoRecord.machine_id))]

    def gravar(self, automation_id: int, modo: str, maquinas: list[tuple[str, bool]], *, por: str | None,
               agora: datetime) -> None:
        """Troca a lista inteira (a ordem é a da lista) e o modo."""
        politica = self.db.get(PoliticaDeDespachoRecord, automation_id)
        if politica is None:
            politica = PoliticaDeDespachoRecord(automation_id=automation_id)
            self.db.add(politica)
        politica.quando_indisponivel = modo
        politica.atualizado_em = agora
        politica.atualizado_por = por
        self.db.execute(delete(MaquinaDoDespachoRecord).where(MaquinaDoDespachoRecord.automation_id == automation_id))
        for ordem, (machine_id, habilitada) in enumerate(maquinas):
            self.db.add(MaquinaDoDespachoRecord(automation_id=automation_id, machine_id=machine_id, ordem=ordem,
                                                habilitada=habilitada))
        self.db.flush()

    def tirar(self, automation_id: int, machine_id: str) -> bool:
        apagadas = self.db.execute(delete(MaquinaDoDespachoRecord).where(
            MaquinaDoDespachoRecord.automation_id == automation_id, MaquinaDoDespachoRecord.machine_id == machine_id))
        return bool(apagadas.rowcount)

    def rodando_na_maquina(self, automation_id: int, machine_id: str) -> int:
        """Execuções desta automação em andamento na máquina (Remover espera elas terminarem)."""
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
        from modules.dispatch.infrastructure.repositories.sqlalchemy_queue_view import ATIVAS
        from modules.fleet.infrastructure.orm.models import AgentRecord
        from modules.orchestration.infrastructure.orm.models import ExecutionAttemptRecord, TaskExecutionRecord

        versoes = select(CatalogAutomationVersionRecord.id).where(CatalogAutomationVersionRecord.automation_id == automation_id)
        return int(self.db.scalar(
            select(func.count()).select_from(ExecutionAttemptRecord)
            .join(TaskExecutionRecord, TaskExecutionRecord.id == ExecutionAttemptRecord.task_execution_id)
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .where(ExecutionAttemptRecord.status.in_(ATIVAS),
                   func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id) == machine_id,
                   TaskExecutionRecord.automation_version_id.in_(versoes))) or 0)
