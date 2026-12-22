"""O tempo de cada execução terminada (regra 12 das estimativas): do início ao fim, as pausas, quantos itens e em
quantas janelas. Base da aba "Quanto tempo leva" (por execução) e da duração prevista na Agenda."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from modules.orchestration.infrastructure.orm.models import (
    ExecutionAttemptRecord,
    ExecutionItemRecord,
    OrchestrationExecutionRecord,
    TaskExecutionRecord,
)
from modules.telemetry.domain.estimativas import ResumoDeExecucao, duracao_liquida, itens_ao_mesmo_tempo
from modules.telemetry.infrastructure.orm.models import AttemptPauseRecord

FINAIS = ("succeeded", "partially_succeeded", "failed", "cancelled", "timed_out", "lost")
ITENS_OK = ("ok", "atencao")
ITENS_ERRO = ("erro",)


def resumos_de_execucoes(db: Session, automation_ids: list[int], limite: int = 12) -> dict[int, list[ResumoDeExecucao]]:
    """As ``limite`` execuções terminadas mais recentes de cada automação, da mais nova para a mais antiga."""
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

    if not automation_ids:
        return {}
    ordem = func.row_number().over(partition_by=CatalogAutomationVersionRecord.automation_id,
                                   order_by=OrchestrationExecutionRecord.completed_at.desc())
    sub = (
        select(CatalogAutomationVersionRecord.automation_id.label("automation_id"),
               OrchestrationExecutionRecord.id.label("execution_id"),
               OrchestrationExecutionRecord.status.label("status"),
               OrchestrationExecutionRecord.started_at.label("inicio"),
               OrchestrationExecutionRecord.completed_at.label("fim"),
               ordem.label("rn"))
        .select_from(TaskExecutionRecord)
        .join(OrchestrationExecutionRecord, OrchestrationExecutionRecord.id == TaskExecutionRecord.execution_id)
        .join(CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == TaskExecutionRecord.automation_version_id)
        .where(CatalogAutomationVersionRecord.automation_id.in_(automation_ids),
               OrchestrationExecutionRecord.status.in_(FINAIS),
               OrchestrationExecutionRecord.started_at.is_not(None),
               OrchestrationExecutionRecord.completed_at.is_not(None))
    ).subquery()
    linhas = db.execute(select(sub).where(sub.c.rn <= limite).order_by(sub.c.fim.desc())).all()
    ids = list(dict.fromkeys(r.execution_id for r in linhas))
    if not ids:
        return {}
    itens: dict[str, list[ExecutionItemRecord]] = defaultdict(list)
    for item in db.scalars(select(ExecutionItemRecord).where(ExecutionItemRecord.execution_id.in_(ids),
                                                             ExecutionItemRecord.started_at.is_not(None))):
        itens[item.execution_id].append(item)
    pausas: dict[str, list[tuple[datetime, datetime | None]]] = defaultdict(list)
    for execucao_id, inicio, fim in db.execute(
        select(TaskExecutionRecord.execution_id, AttemptPauseRecord.started_at, AttemptPauseRecord.ended_at)
        .join(ExecutionAttemptRecord, ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id)
        .join(AttemptPauseRecord, AttemptPauseRecord.execution_attempt_id == ExecutionAttemptRecord.id)
        .where(TaskExecutionRecord.execution_id.in_(ids))
    ):
        pausas[execucao_id].append((inicio, fim))
    saida: dict[int, list[ResumoDeExecucao]] = defaultdict(list)
    vistos: set[str] = set()
    for r in linhas:
        if r.execution_id in vistos:  # execução com dois jobs: uma linha só
            continue
        vistos.add(r.execution_id)
        suas = itens.get(r.execution_id, [])
        _, pausado = duracao_liquida(r.inicio, r.fim, pausas.get(r.execution_id, []))
        janelas = itens_ao_mesmo_tempo([(i.item_key, i.started_at, i.completed_at) for i in suas], r.fim) if suas else 1
        saida[r.automation_id].append(ResumoDeExecucao(
            execution_id=r.execution_id, situacao=r.status, inicio=r.inicio, fim=r.fim,
            duracao_s=max((r.fim - r.inicio).total_seconds(), 0.0), pausado_s=pausado,
            itens=len({i.item_key for i in suas}),
            itens_ok=len({i.item_key for i in suas if i.status in ITENS_OK}),
            itens_erro=len({i.item_key for i in suas if i.status in ITENS_ERRO}),
            janelas=janelas))
    return dict(saida)
