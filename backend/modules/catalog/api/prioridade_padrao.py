"""A prioridade padrão da automação (Técnico › Como roda, 17/12/2026; ADR-079).

Vale para os pedidos que não dizem a prioridade (Executar, agendamento, webhook, fluxos); a fila a envelhece
(um nível a cada 30 minutos, até Alta). Mudar não mexe em quem já está rodando nem nos jobs já na fila: eles
guardam a prioridade de quando foram pedidos. Quem edita a automação (``can_edit``), com auditoria.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import ensure_automation_action
from modules.access.api.dependencies import get_current_user
from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.adapters import build_governance_adapters

router = APIRouter(prefix="/automations/{automation_id}", tags=["automations"])

PRIORIDADES = ("critical", "high", "normal", "low")


@router.patch("/prioridade-padrao")
def mudar_prioridade_padrao(automation_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                            user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """``{"prioridade": "critical"|"high"|"normal"|"low"}``."""
    ensure_automation_action(db, user, automation_id, "can_edit")
    prioridade = corpo.get("prioridade")
    if prioridade not in PRIORIDADES:
        raise HTTPException(status_code=422, detail="Escolha Crítica, Alta, Normal ou Baixa.")
    automacao = db.get(CatalogAutomationRecord, automation_id)
    if automacao is None:
        raise HTTPException(status_code=404, detail="Automação não encontrada.")
    antes = automacao.default_priority
    if antes != prioridade:
        automacao.default_priority = prioridade
        build_governance_adapters(db).audit.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="user", actor_id=str(getattr(user, "id", "") or "") or None,
            action="automacao.prioridade_padrao_alterada", resource_type="automation", resource_id=str(automation_id),
            before={"prioridade": antes}, after={"prioridade": prioridade}, occurred_at=datetime.now(UTC)))
        db.commit()
    return {"id": automation_id, "prioridade_padrao": prioridade}
