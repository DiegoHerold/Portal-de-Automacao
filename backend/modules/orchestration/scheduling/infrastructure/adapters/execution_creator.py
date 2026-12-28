from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from modules.catalog.infrastructure.repositories import SqlAlchemyCatalogRepository
from modules.dispatch.application.use_cases import ScheduleTaskExecution
from modules.dispatch.infrastructure.adapters import build_dispatch_adapters
from modules.orchestration.application.dto import ActorDTO, CreateAutomationExecutionCommand
from modules.orchestration.application.use_cases import CreateAutomationExecution, GetExecutionDetails
from modules.orchestration.infrastructure.adapters import build_orchestration_adapters
from modules.orchestration.scheduling.application.dto import ScheduleDTO, ScheduleExecutionDTO


class ModuleScheduleExecutionCreator:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create_execution(self, schedule: ScheduleDTO, schedule_execution: ScheduleExecutionDTO, actor: ActorDTO) -> dict:
        if schedule.target_type == "flow":
            raise ValueError("Agendar fluxo ainda não está disponível.")
        return self._create_automation(schedule, schedule_execution, actor)

    def _create_automation(self, schedule: ScheduleDTO, schedule_execution: ScheduleExecutionDTO, actor: ActorDTO) -> dict:
        lista_inteira = self._lista_inteira(schedule)
        if lista_inteira is not None:
            return lista_inteira
        version_id = schedule.automation_version_id
        if version_id is None:
            if schedule.automation_id is None:
                raise ValueError("Automation schedule requires automation_id or automation_version_id.")
            latest = SqlAlchemyCatalogRepository(self.db).get_latest_published_version(schedule.automation_id)
            if latest is None:
                raise ValueError("Automation does not have a published version.")
            version_id = latest.id
        adapters = build_orchestration_adapters(self.db)
        command_payload = {
            "schedule_id": schedule.id,
            "schedule_execution_id": schedule_execution.id,
            "automation_version_id": version_id,
            "payload": schedule.payload,
        }
        details = CreateAutomationExecution(
            adapters.executions,
            adapters.tasks,
            adapters.attempts,
            adapters.offers,
            adapters.automation_versions,
            adapters.agent_selection,
            adapters.commands,
            adapters.outbox,
            adapters.audit,
            adapters.idempotency,
            adapters.transaction,
        ).execute(
            CreateAutomationExecutionCommand(
                automation_version_id=int(version_id),
                actor=actor,
                parameters=schedule.payload,
                priority=0,
                origin="schedule",
                correlation_id=schedule_execution.id,
                idempotency_key=f"schedule:{schedule.id}:{schedule_execution.scheduled_for.isoformat()}",
                request_hash=hashlib.sha256(json.dumps(command_payload, sort_keys=True, default=str).encode("utf-8")).hexdigest(),
            )
        )
        if details.tasks:
            dispatch_adapters = build_dispatch_adapters(self.db)
            ScheduleTaskExecution(
                dispatch_adapters.ready_tasks,
                dispatch_adapters.attempts,
                dispatch_adapters.offers,
                dispatch_adapters.automation_versions,
                dispatch_adapters.candidates,
                dispatch_adapters.decisions,
                dispatch_adapters.reservations,
                dispatch_adapters.locks,
                dispatch_adapters.commands,
                dispatch_adapters.outbox,
                dispatch_adapters.transaction,
            ).execute(details.tasks[0].id)
            adapters = build_orchestration_adapters(self.db)
            details = GetExecutionDetails(
                adapters.executions,
                adapters.tasks,
                adapters.attempts,
                adapters.offers,
                adapters.automation_versions,
                adapters.agent_selection,
            ).execute(details.execution.id)
        return {"execution_id": details.execution.id, "flow_execution_id": None, "target_type": "automation"}

    def _lista_inteira(self, schedule: ScheduleDTO) -> dict | None:
        """28/12/2026: automação que roda a lista inteira (``itens.juntos`` ou ``itens.selecionar: false``, como o DET)
        recebe, no agendamento, todos os itens ativos de agora, pelo mesmo pedido do Executar. Antes ia sem nenhum item
        e a automação parava ("Cadastre as empresas..."). As outras seguem como antes."""
        from fastapi import HTTPException

        from modules.catalog.api.itens import pedir_execucao_da_automacao
        from modules.catalog.infrastructure.repositories.sqlalchemy_itens import SqlAlchemyItemRegistry

        automation_id = schedule.automation_id
        if automation_id is None and schedule.automation_version_id is not None:
            versao = SqlAlchemyCatalogRepository(self.db).get_version(schedule.automation_version_id)
            automation_id = getattr(versao, "automation_id", None)
        if automation_id is None:
            return None
        spec = SqlAlchemyItemRegistry(self.db).spec(int(automation_id))
        if spec is None or not (spec.together or not spec.selectable):
            return None
        try:
            resultado = pedir_execucao_da_automacao(
                self.db, int(automation_id), {"todos": True, "parametros": dict(schedule.payload or {})},
                solicitante=str(getattr(schedule, "created_by", None) or "agendamento"), origem="schedule")
        except HTTPException as exc:  # o mesmo motivo do Executar, no histórico do agendamento
            detalhe = exc.detail if isinstance(exc.detail, str) else "Campos do agendamento inválidos: " + json.dumps(
                exc.detail.get("campos", exc.detail) if isinstance(exc.detail, dict) else exc.detail, ensure_ascii=False)
            raise ValueError(detalhe) from exc
        return {"execution_id": resultado.get("execution_id"), "flow_execution_id": None, "target_type": "automation",
                "itens": len(resultado.get("itens") or [])}
