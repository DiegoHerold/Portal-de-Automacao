"""Limpeza do sistema nas tabelas da Fleet (regras em ``governance/domain/configuracoes.py``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from modules.fleet.infrastructure.orm.models import (
    AgentChallengeRecord,
    AgentDiagnosticRecord,
    AgentEnrollmentRequestRecord,
    AgentResourceSnapshotRecord,
    AgentSessionRecord,
    DirectChallengeRecord,
    DirectEnrollmentCodeRecord,
    DirectSessionRecord,
    InteractiveSessionSnapshotRecord,
)
from modules.shared.infrastructure.limpeza import apagar_em_lote


def _menos_o_ultimo_de_cada_agent(db: Session, modelo: Any, corte: datetime, lote: int) -> int:
    """Medições antigas, mas a última de cada Agent fica (a tela da máquina mostra a última)."""
    ultimo = select(modelo.id).distinct(modelo.agent_id).order_by(modelo.agent_id, modelo.observed_at.desc())
    return apagar_em_lote(db, modelo.id, modelo.observed_at < corte, modelo.id.not_in(ultimo), lote=lote)


def recursos(db: Session, corte: datetime, lote: int) -> int:
    return _menos_o_ultimo_de_cada_agent(db, AgentResourceSnapshotRecord, corte, lote)


def sessoes(db: Session, corte: datetime, lote: int) -> int:
    return _menos_o_ultimo_de_cada_agent(db, InteractiveSessionSnapshotRecord, corte, lote)


def diagnosticos(db: Session, corte: datetime, lote: int) -> int:
    return apagar_em_lote(db, AgentDiagnosticRecord.id, AgentDiagnosticRecord.completed_at < corte, lote=lote)


def sessoes_diretas(db: Session, corte: datetime, lote: int) -> int:
    """Sessões e desafios de login do modo direto vencidos (ou revogados/usados) antes do corte."""
    sessoes_vencidas = apagar_em_lote(
        db, DirectSessionRecord.id,
        or_(DirectSessionRecord.expires_at < corte, DirectSessionRecord.revoked_at < corte), lote=lote)
    desafios = apagar_em_lote(
        db, DirectChallengeRecord.id,
        or_(DirectChallengeRecord.expires_at < corte, DirectChallengeRecord.used_at < corte), lote=lote)
    return sessoes_vencidas + desafios


def sessoes_dos_agents(db: Session, corte: datetime, lote: int) -> int:
    """Sessões e desafios do Agent vencidos (ou revogados/usados) antes do corte."""
    sessoes_vencidas = apagar_em_lote(
        db, AgentSessionRecord.id,
        or_(AgentSessionRecord.expires_at < corte, AgentSessionRecord.revoked_at < corte), lote=lote)
    desafios = apagar_em_lote(
        db, AgentChallengeRecord.id,
        or_(AgentChallengeRecord.expires_at < corte, AgentChallengeRecord.consumed_at < corte), lote=lote)
    return sessoes_vencidas + desafios


def codigos_vencidos(db: Session, corte: datetime, lote: int) -> int:
    """Códigos do modo direto que venceram sem uso e pedidos de cadastro de Agent vencidos ou
    recusados. Os usados e os aprovados ficam (mostram quem cadastrou o quê)."""
    agents = apagar_em_lote(
        db, AgentEnrollmentRequestRecord.id,
        AgentEnrollmentRequestRecord.status != "aprovado",
        func.coalesce(AgentEnrollmentRequestRecord.decided_at, AgentEnrollmentRequestRecord.expires_at) < corte,
        lote=lote)
    diretas = apagar_em_lote(
        db, DirectEnrollmentCodeRecord.id,
        DirectEnrollmentCodeRecord.used_at.is_(None), DirectEnrollmentCodeRecord.expires_at < corte, lote=lote)
    return agents + diretas
