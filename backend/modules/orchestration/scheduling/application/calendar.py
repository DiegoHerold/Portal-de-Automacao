"""Consulta de aplicacao para a Central de Agendamentos (GET /schedules/calendar).

Este modulo NAO produz efeitos de dominio: nunca cria Execution, ScheduleExecution
ou qualquer outro registro. Ele apenas combina:

  Schedule (regra de recorrencia)
    -> ocorrencias futuras/possiveis calculadas em memoria (cron / interval / once)
  ScheduleExecutionRecord (ocorrencia concreta, persistida quando disparada ou pulada)
  Execution / FlowExecution (execucao operacional real, quando existe)

em uma lista unica de "itens de calendario", com status temporal calculado no
servidor (nao no relogio do navegador), estimativa de duracao a partir do
historico real, e agrupamento de sobreposicao para o frontend distribuir em
lanes sem gerar coordenadas de pixel.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from croniter import croniter
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from modules.access.infrastructure.orm.models import AccessUserRecord
from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord, CatalogAutomationVersionRecord
from modules.fleet.infrastructure.orm.models import AgentRecord
from modules.orchestration.infrastructure.orm.models import (
    ExecutionAttemptRecord,
    OrchestrationExecutionRecord,
    TaskExecutionRecord,
)
from modules.orchestration.scheduling.application.dto import (
    ScheduleCalendarDensityBucketDTO,
    ScheduleCalendarItemDTO,
    ScheduleCalendarProgressDTO,
    ScheduleCalendarRangeDTO,
    ScheduleCalendarResultDTO,
    ScheduleCalendarSummaryDTO,
    ScheduleDTO,
)
from modules.orchestration.scheduling.domain import aware, timezone_or_default
from modules.orchestration.scheduling.infrastructure.orm.models import Schedule, ScheduleExecutionRecord

MAX_RANGE_DAYS = 93
MAX_SCHEDULES = 500
MAX_OCCURRENCES_PER_SCHEDULE = 500
MIN_VISUAL_WIDTH_SECONDS = 15 * 60
ACTIVE_SCHEDULE_EXECUTION_STATUSES = {"created", "running"}
FINISHED_EXECUTION_STATUSES = {"succeeded", "partially_succeeded", "failed", "cancelled", "timed_out"}


logger = logging.getLogger(__name__)


class CalendarQueryError(ValueError):
    pass


# --------------------------------------------------------------------------------------
# Funcoes puras (sem I/O) - cobertas por testes unitarios diretos.
# --------------------------------------------------------------------------------------


def occurrences_in_window(schedule: ScheduleDTO, window_start: datetime, window_end: datetime) -> list[datetime]:
    """Calcula ocorrencias possiveis de um Schedule dentro da janela, sem tocar o banco."""
    tz = timezone_or_default(schedule.timezone)
    local_start = aware(window_start).astimezone(tz)
    local_end = aware(window_end).astimezone(tz)
    if schedule.schedule_type == "interval":
        return _interval_occurrences(schedule, local_start, local_end)
    if not schedule.cron_expression or not croniter.is_valid(schedule.cron_expression):
        return []
    occurrences: list[datetime] = []
    iterator = croniter(schedule.cron_expression, local_start - timedelta(seconds=1))
    for _ in range(MAX_OCCURRENCES_PER_SCHEDULE):
        occurs_at = iterator.get_next(datetime)
        if occurs_at > local_end:
            break
        occurrences.append(occurs_at)
        if schedule.is_one_time:
            break
    return occurrences


def _interval_occurrences(schedule: ScheduleDTO, window_start: datetime, window_end: datetime) -> list[datetime]:
    seconds = int(schedule.interval_seconds or 0)
    if seconds < 1:
        return []
    anchor = schedule.next_run_at or schedule.last_run_at or schedule.created_at
    if anchor is None:
        return []
    anchor = aware(anchor)
    step = timedelta(seconds=seconds)
    cursor = anchor
    guard = 0
    while cursor > window_start and guard < MAX_OCCURRENCES_PER_SCHEDULE * 4:
        cursor -= step
        guard += 1
    while cursor < window_start and guard < MAX_OCCURRENCES_PER_SCHEDULE * 4:
        cursor += step
        guard += 1
    occurrences: list[datetime] = []
    while cursor <= window_end and len(occurrences) < MAX_OCCURRENCES_PER_SCHEDULE:
        occurrences.append(cursor)
        cursor += step
    return occurrences


def classify_temporal_status(
    *,
    now: datetime,
    schedule_status: str,
    planned_start: datetime,
    misfire_grace_seconds: int,
    overlap_policy: str,
    record_status: str | None,
    record_started_at: datetime | None,
    record_reason: str | None,
    exec_status: str | None,
    has_conflicting_active_execution: bool,
) -> tuple[str, str | None]:
    """Classifica um item em passado/presente/futuro. Retorna (temporal_status, reason_label).

    Regra de atraso usa exclusivamente dados do servidor (misfire_grace_seconds do
    Schedule), nunca o relogio do navegador.
    """
    if record_status is None:
        if planned_start > now:
            if schedule_status in {"paused", "disabled"}:
                return "future_paused", "Agendamento pausado"
            if overlap_policy == "forbid" and has_conflicting_active_execution:
                return "future_overlap_risk", "Aguardando liberação"
            return "future_scheduled", None
        delay_seconds = (now - planned_start).total_seconds()
        if delay_seconds <= 90:
            return "awaiting_trigger", None
        if delay_seconds <= misfire_grace_seconds:
            return "delayed", None
        return "delayed", "Aguardando processamento do disparo"

    if record_status == "skipped":
        if record_reason == "overlap_forbid":
            return "past_skipped_overlap", "Ignorada por overlap"
        if record_reason == "misfire_skip":
            return "past_skipped_misfire", "Misfire ignorado"
        return "past_skipped_overlap", "Ignorada"

    if record_status == "failed" and record_started_at is None:
        return "past_dispatch_failed", "Falha ao disparar"

    effective = exec_status or record_status
    mapping = {
        "created": ("preparing", None),
        "pending": ("preparing", None),
        "running": ("running", None),
        "cancelling": ("cancelling", None),
        "succeeded": ("past_succeeded", None),
        "partially_succeeded": ("past_partial", None),
        "failed": ("past_failed", None),
        "cancelled": ("past_cancelled", None),
        "timed_out": ("past_timed_out", None),
    }
    return mapping.get(effective, ("past_unknown", None))


@dataclass(frozen=True)
class _Interval:
    key: int
    start: datetime
    end: datetime


def compute_overlap_groups(intervals: list[_Interval]) -> dict[int, tuple[int, int, int]]:
    """Agrupa intervalos que se sobrepoem em componentes conexos.

    Retorna {key: (overlap_group, overlap_index, overlap_count)}. Nao depende de
    pixels/coordenadas - o frontend decide o layout visual a partir do grupo.
    """
    normalized = [
        _Interval(key=iv.key, start=iv.start, end=max(iv.end, iv.start + timedelta(seconds=MIN_VISUAL_WIDTH_SECONDS)))
        for iv in intervals
    ]
    order = sorted(normalized, key=lambda iv: (iv.start, iv.end))
    groups: dict[int, tuple[int, int, int]] = {}
    group_id = 0
    i = 0
    n = len(order)
    while i < n:
        group_id += 1
        current_end = order[i].end
        members = [order[i]]
        j = i + 1
        while j < n and order[j].start < current_end:
            current_end = max(current_end, order[j].end)
            members.append(order[j])
            j += 1
        for idx, member in enumerate(members):
            groups[member.key] = (group_id, idx, len(members))
        i = j
    return groups


def bucketize_density(
    effective_starts: list[datetime],
    window_start: datetime,
    window_end: datetime,
    bucket_seconds: int,
) -> list[ScheduleCalendarDensityBucketDTO]:
    if bucket_seconds <= 0 or window_end <= window_start:
        return []
    bounds: list[tuple[datetime, datetime]] = []
    cursor = window_start
    while cursor < window_end:
        nxt = min(cursor + timedelta(seconds=bucket_seconds), window_end)
        bounds.append((cursor, nxt))
        cursor = nxt
    counts = [0] * len(bounds)
    for ts in effective_starts:
        for idx, (b_from, b_to) in enumerate(bounds):
            if b_from <= ts < b_to:
                counts[idx] += 1
                break
        else:
            if bounds and ts == bounds[-1][1]:
                counts[-1] += 1
    max_count = max(counts, default=0)
    result: list[ScheduleCalendarDensityBucketDTO] = []
    for (b_from, b_to), count in zip(bounds, counts):
        if count == 0 or max_count == 0:
            level = "none"
        elif count <= max(1, round(max_count * 0.34)):
            level = "low"
        elif count <= max(1, round(max_count * 0.67)):
            level = "medium"
        else:
            level = "high"
        result.append(ScheduleCalendarDensityBucketDTO(bucket_from=b_from, bucket_to=b_to, count=count, level=level))
    return result


def bucket_seconds_for_view(view: str) -> int:
    if view in {"day", "now"}:
        return 1800
    if view == "week":
        return 3600
    return 86400


def _status_matches(temporal_status: str, requested: str) -> bool:
    if temporal_status == requested:
        return True
    aliases = {
        "running": {"preparing", "running", "cancelling", "awaiting_trigger", "delayed"},
        "failed": {"past_failed", "past_timed_out", "past_dispatch_failed"},
        "completed": {"past_succeeded", "past_partial"},
        "succeeded": {"past_succeeded", "past_partial"},
        "future": None,
        "past": None,
    }
    if requested == "future":
        return temporal_status.startswith("future_")
    if requested == "past":
        return temporal_status.startswith("past_")
    return temporal_status in (aliases.get(requested) or set())


# --------------------------------------------------------------------------------------
# Orquestrador (I/O) - le Schedules, ScheduleExecutions, Executions e FlowExecutions reais.
# --------------------------------------------------------------------------------------


def build_schedule_calendar(
    db: Session,
    *,
    date_from: date,
    date_to: date,
    display_timezone: str = "America/Sao_Paulo",
    view: str = "month",
    target_type: str = "all",
    automation_ids: list[int] | None = None,
    flow_ids: list[str] | None = None,
    statuses: list[str] | None = None,
    owners: list[str] | None = None,
    search: str | None = None,
    now: datetime | None = None,
) -> ScheduleCalendarResultDTO:
    if date_to < date_from:
        raise CalendarQueryError("date_to deve ser maior ou igual a date_from.")
    if (date_to - date_from).days > MAX_RANGE_DAYS:
        raise CalendarQueryError(f"Intervalo maximo permitido e de {MAX_RANGE_DAYS} dias.")

    tz = timezone_or_default(display_timezone)
    window_start = datetime.combine(date_from, time.min, tzinfo=tz)
    window_end = datetime.combine(date_to, time.max, tzinfo=tz)
    current_time = aware(now) if now else datetime.now(UTC)

    schedules = _load_schedules(db, target_type=target_type, automation_ids=automation_ids, flow_ids=flow_ids, owners=owners)
    schedule_by_id = {s.id: s for s in schedules}

    if not schedules:
        return ScheduleCalendarResultDTO(
            range=ScheduleCalendarRangeDTO(date_from=window_start, date_to=window_end, timezone=display_timezone),
            items=[],
            summary=ScheduleCalendarSummaryDTO(total=0, completed=0, running=0, failed=0, future=0, cancelled=0, skipped=0, peak_from=None, peak_to=None, peak_count=0),
            density=bucketize_density([], window_start, window_end, bucket_seconds_for_view(view)),
        )

    schedule_ids = [s.id for s in schedules if s.id is not None]

    record_rows = db.scalars(
        select(ScheduleExecutionRecord).where(
            ScheduleExecutionRecord.schedule_id.in_(schedule_ids),
            ScheduleExecutionRecord.scheduled_for <= window_end,
            or_(
                ScheduleExecutionRecord.completed_at.is_(None),
                ScheduleExecutionRecord.completed_at >= window_start,
            ),
        )
    ).all()
    records_by_schedule: dict[int, list[ScheduleExecutionRecord]] = {}
    for row in record_rows:
        records_by_schedule.setdefault(row.schedule_id, []).append(row)

    active_earlier_by_schedule: dict[int, list[datetime]] = {}
    for schedule_id, rows in records_by_schedule.items():
        active_earlier_by_schedule[schedule_id] = [
            aware(r.scheduled_for) for r in rows if r.status in ACTIVE_SCHEDULE_EXECUTION_STATUSES
        ]

    execution_ids = {r.execution_id for r in record_rows if r.execution_id}
    flow_execution_ids = {r.flow_execution_id for r in record_rows if r.flow_execution_id}

    executions_by_id: dict[str, OrchestrationExecutionRecord] = {}
    if execution_ids:
        for row in db.scalars(select(OrchestrationExecutionRecord).where(OrchestrationExecutionRecord.id.in_(execution_ids))).all():
            executions_by_id[row.id] = row

    # Agendar fluxo ainda não está disponível (docs/telas/fluxos.md): sem execuções de fluxo na agenda.
    flow_executions_by_id: dict[str, Any] = {}
    progress_by_flow_execution: dict[str, ScheduleCalendarProgressDTO] = {}
    agent_by_execution = _load_agent_names(db, execution_ids)
    duration_estimates = _load_duration_estimates(db, schedules)
    target_names = _load_target_names(db, schedules)
    responsible_names = _load_responsible_names(db, {s.created_by for s in schedules if s.created_by})

    draft_items: list[ScheduleCalendarItemDTO] = []
    consumed_record_ids: set[str] = set()

    for schedule in schedules:
        if schedule.id is None:
            continue
        occurrence_times = occurrences_in_window(schedule, window_start, window_end)
        schedule_records = sorted(records_by_schedule.get(schedule.id, []), key=lambda r: r.scheduled_for)

        matched_ids: set[str] = set()
        for occurs_at in occurrence_times:
            record = _find_matching_record(occurs_at, schedule_records, matched_ids)
            if record is not None:
                matched_ids.add(record.id)
            draft_items.append(
                _build_item(
                    schedule=schedule,
                    planned_start=aware(occurs_at),
                    record=record,
                    now=current_time,
                    executions_by_id=executions_by_id,
                    flow_executions_by_id=flow_executions_by_id,
                    progress_by_flow_execution=progress_by_flow_execution,
                    agent_by_execution=agent_by_execution,
                    duration_estimates=duration_estimates,
                    target_names=target_names,
                    responsible_names=responsible_names,
                    active_earlier=active_earlier_by_schedule.get(schedule.id, []),
                )
            )
            consumed_record_ids.add(record.id) if record else None

        # ScheduleExecutions reais que nao bateram com nenhuma ocorrencia calculada
        # (ex.: disparo manual, drift de intervalo) ainda precisam aparecer.
        for record in schedule_records:
            if record.id in matched_ids:
                continue
            draft_items.append(
                _build_item(
                    schedule=schedule,
                    planned_start=aware(record.scheduled_for),
                    record=record,
                    now=current_time,
                    executions_by_id=executions_by_id,
                    flow_executions_by_id=flow_executions_by_id,
                    progress_by_flow_execution=progress_by_flow_execution,
                    agent_by_execution=agent_by_execution,
                    duration_estimates=duration_estimates,
                    target_names=target_names,
                    responsible_names=responsible_names,
                    active_earlier=active_earlier_by_schedule.get(schedule.id, []),
                )
            )

    draft_items = _com_a_fila(db, draft_items, schedule_by_id, current_time)
    filtered_items = _apply_post_filters(draft_items, statuses=statuses, search=search)

    intervals = [
        _Interval(key=idx, start=item.predicted_start or item.planned_start,
                  end=item.effective_end or item.predicted_start or item.planned_start)
        for idx, item in enumerate(filtered_items)
    ]
    overlap_info = compute_overlap_groups(intervals)
    final_items: list[ScheduleCalendarItemDTO] = []
    for idx, item in enumerate(filtered_items):
        group, index, count = overlap_info.get(idx, (None, None, None))
        final_items.append(
            ScheduleCalendarItemDTO(
                **{**item.__dict__, "overlap_group": group, "overlap_index": index, "overlap_count": count}
            )
        )

    summary = _build_summary(final_items)
    density = bucketize_density(
        [item.planned_start for item in final_items],
        window_start,
        window_end,
        bucket_seconds_for_view(view),
    )

    return ScheduleCalendarResultDTO(
        range=ScheduleCalendarRangeDTO(date_from=window_start, date_to=window_end, timezone=display_timezone),
        items=final_items,
        summary=summary,
        density=density,
    )


def _find_matching_record(
    occurs_at: datetime,
    schedule_records: list[ScheduleExecutionRecord],
    already_matched: set[str],
) -> ScheduleExecutionRecord | None:
    occurs_aware = aware(occurs_at)
    for record in schedule_records:
        if record.id in already_matched:
            continue
        if abs((aware(record.scheduled_for) - occurs_aware).total_seconds()) <= 1:
            return record
    return None


def _build_item(
    *,
    schedule: ScheduleDTO,
    planned_start: datetime,
    record: ScheduleExecutionRecord | None,
    now: datetime,
    executions_by_id: dict[str, OrchestrationExecutionRecord],
    flow_executions_by_id: dict[str, Any],
    progress_by_flow_execution: dict[str, ScheduleCalendarProgressDTO],
    agent_by_execution: dict[str, str],
    duration_estimates: dict[tuple[str, str], tuple[float, str, int]],
    target_names: dict[tuple[str, str], tuple[str, str | None]],
    responsible_names: dict[str, str],
    active_earlier: list[datetime],
) -> ScheduleCalendarItemDTO:
    execution = executions_by_id.get(record.execution_id) if record and record.execution_id else None
    flow_execution = flow_executions_by_id.get(record.flow_execution_id) if record and record.flow_execution_id else None

    actual_start = (execution.started_at if execution else None) or (flow_execution.started_at if flow_execution else None)
    actual_end = (execution.completed_at if execution else None) or (flow_execution.completed_at if flow_execution else None)
    exec_status = (flow_execution.status if flow_execution else None) or (execution.status if execution else None)
    record_reason = None
    if record and isinstance(record.result, dict):
        record_reason = record.result.get("reason")

    has_conflict = any(t < planned_start for t in active_earlier)

    temporal_status, reason = classify_temporal_status(
        now=now,
        schedule_status=schedule.status,
        planned_start=planned_start,
        misfire_grace_seconds=schedule.misfire_grace_seconds,
        overlap_policy=schedule.overlap_policy,
        record_status=record.status if record else None,
        record_started_at=record.started_at if record else None,
        record_reason=record_reason,
        exec_status=exec_status,
        has_conflicting_active_execution=has_conflict,
    )

    target_key = (
        ("automation", str(schedule.automation_version_id or schedule.automation_id))
        if schedule.target_type == "automation"
        else ("flow", str(schedule.flow_version_id))
    )
    target_name, target_version = target_names.get(target_key, (schedule.name or "—", None))

    estimate_key = (
        ("automation_version", str(schedule.automation_version_id))
        if schedule.automation_version_id
        else ("automation", str(schedule.automation_id))
        if schedule.automation_id
        else ("flow_version", str(schedule.flow_version_id))
    )
    estimated_duration_seconds: float | None = None
    estimation_confidence: str | None = None
    if estimate_key in duration_estimates:
        estimated_duration_seconds, estimation_confidence, _ = duration_estimates[estimate_key]

    duration_seconds = None
    if actual_start and actual_end:
        duration_seconds = (aware(actual_end) - aware(actual_start)).total_seconds()

    is_estimated = duration_seconds is None and estimated_duration_seconds is not None
    effective_end = None
    if actual_end:
        effective_end = aware(actual_end)
    elif is_estimated and temporal_status in {"running", "preparing", "cancelling", "future_scheduled", "future_overlap_risk", "delayed", "awaiting_trigger"}:
        base = aware(actual_start) if actual_start else planned_start
        effective_end = base + timedelta(seconds=estimated_duration_seconds)

    progress = progress_by_flow_execution.get(record.flow_execution_id) if record and record.flow_execution_id else None

    agent_name = agent_by_execution.get(record.execution_id) if record and record.execution_id else None

    item_id = record.id if record else f"virtual:{schedule.id}:{planned_start.isoformat()}"

    return ScheduleCalendarItemDTO(
        id=item_id,
        schedule_id=int(schedule.id),
        schedule_execution_id=record.id if record else None,
        execution_id=record.execution_id if record else None,
        flow_execution_id=record.flow_execution_id if record else None,
        target_type=schedule.target_type,
        target_id=str(schedule.automation_id or schedule.automation_version_id or schedule.flow_id or schedule.flow_version_id or ""),
        target_version=target_version,
        target_name=target_name,
        schedule_name=schedule.name,
        planned_start=planned_start,
        actual_start=aware(actual_start) if actual_start else None,
        actual_end=aware(actual_end) if actual_end else None,
        effective_end=effective_end,
        status=exec_status or (record.status if record else "planned"),
        temporal_status=temporal_status,
        reason=reason,
        progress=progress,
        responsible=responsible_names.get(schedule.created_by or "", schedule.created_by),
        agent=agent_name,
        duration_seconds=duration_seconds,
        estimated_duration_seconds=estimated_duration_seconds,
        estimation_confidence=estimation_confidence,
        is_estimated=is_estimated,
        recurrence_type=schedule.recurrence_type,
        schedule_type=schedule.schedule_type,
        timezone=schedule.timezone,
        is_one_time=schedule.is_one_time,
    )


# Agenda pela previsão (ADR-099): até onde se projeta a fila e quantas ocorrências, para a conta continuar leve.
PROJECAO_DA_FILA = timedelta(days=7)
MAX_PROJETADAS = 300
_A_PROJETAR = {"future_scheduled", "future_overlap_risk", "awaiting_trigger", "delayed"}


def _com_a_fila(db: Session, items: list[ScheduleCalendarItemDTO], schedule_by_id: dict[int | None, ScheduleDTO],
                now: datetime) -> list[ScheduleCalendarItemDTO]:
    """Cada execução agendada que ainda não começou começa no horário dela ou quando uma máquina que pode rodá-la
    ficar livre (o que está rodando, a fila e as agendadas antes, cada uma pela sua previsão), e termina pela
    previsão dela. A mesma conta e as mesmas máquinas da Fila (``prever_agendados``)."""
    candidatos = sorted(
        (i for i in items
         if i.target_type == "automation" and i.execution_id is None and i.estimated_duration_seconds
         and i.temporal_status in _A_PROJETAR and i.planned_start <= now + PROJECAO_DA_FILA),
        key=lambda i: i.planned_start)[:MAX_PROJETADAS]
    versoes = {int(s.automation_version_id) for i in candidatos
               if (s := schedule_by_id.get(i.schedule_id)) and not s.automation_id and s.automation_version_id}
    da_versao = dict(db.execute(select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.automation_id)
                                .where(CatalogAutomationVersionRecord.id.in_(versoes))).all()) if versoes else {}
    pedidos = []
    for item in candidatos:
        schedule = schedule_by_id.get(item.schedule_id)
        if schedule is None:
            continue
        automation_id = schedule.automation_id or da_versao.get(int(schedule.automation_version_id or 0))
        if not automation_id:
            continue
        pedidos.append({"id": item.id, "automation_id": int(automation_id),
                        "version_id": int(schedule.automation_version_id) if schedule.automation_version_id else None,
                        "estimativa_s": float(item.estimated_duration_seconds), "quando": max(item.planned_start, now)})
    if not pedidos:
        return items
    try:
        from modules.dispatch.infrastructure.adapters.fila import prever_agendados

        previsoes = prever_agendados(db, now, pedidos)
    except Exception:  # a agenda continua no horário se a fila não puder ser lida
        logger.warning("Agenda: não deu para projetar a fila.", exc_info=True)
        return items
    saida = []
    for item in items:
        previsao = previsoes.get(item.id)
        if previsao is None or previsao.inicio is None:
            saida.append(item)
            continue
        inicio = previsao.inicio if previsao.inicio > item.planned_start + timedelta(seconds=30) else None
        saida.append(replace(item, predicted_start=inicio, predicted_machine=previsao.maquina_id,
                             effective_end=previsao.fim or item.effective_end))
    return saida


def _apply_post_filters(
    items: list[ScheduleCalendarItemDTO],
    *,
    statuses: list[str] | None,
    search: str | None,
) -> list[ScheduleCalendarItemDTO]:
    result = items
    if statuses:
        result = [item for item in result if any(_status_matches(item.temporal_status, s) for s in statuses)]
    if search:
        term = search.strip().lower()
        if term:
            result = [
                item
                for item in result
                if term in (item.schedule_name or "").lower()
                or term in (item.target_name or "").lower()
                or term in (item.responsible or "").lower()
                or term in str(item.schedule_id)
                or term in (item.target_id or "").lower()
            ]
    return result


def _build_summary(items: list[ScheduleCalendarItemDTO]) -> ScheduleCalendarSummaryDTO:
    completed = sum(1 for i in items if i.temporal_status in {"past_succeeded", "past_partial"})
    running = sum(1 for i in items if i.temporal_status in {"preparing", "running", "cancelling", "awaiting_trigger", "delayed"})
    failed = sum(1 for i in items if i.temporal_status in {"past_failed", "past_timed_out", "past_dispatch_failed"})
    future = sum(1 for i in items if i.temporal_status.startswith("future_"))
    cancelled = sum(1 for i in items if i.temporal_status == "past_cancelled")
    skipped = sum(1 for i in items if i.temporal_status in {"past_skipped_overlap", "past_skipped_misfire"})

    peak_from = peak_to = None
    peak_count = 0
    groups: dict[int, list[ScheduleCalendarItemDTO]] = {}
    for item in items:
        if item.overlap_group is not None and (item.overlap_count or 0) > 1:
            groups.setdefault(item.overlap_group, []).append(item)
    if groups:
        biggest = max(groups.values(), key=len)
        peak_count = len(biggest)
        peak_from = min(i.planned_start for i in biggest)
        ends = [i.effective_end or i.planned_start for i in biggest]
        peak_to = max(ends)

    return ScheduleCalendarSummaryDTO(
        total=len(items),
        completed=completed,
        running=running,
        failed=failed,
        future=future,
        cancelled=cancelled,
        skipped=skipped,
        peak_from=peak_from,
        peak_to=peak_to,
        peak_count=peak_count,
    )


# --------------------------------------------------------------------------------------
# Carregamento em lote (evita N+1).
# --------------------------------------------------------------------------------------


def _load_schedules(
    db: Session,
    *,
    target_type: str,
    automation_ids: list[int] | None,
    flow_ids: list[str] | None,
    owners: list[str] | None,
) -> list[ScheduleDTO]:
    from modules.orchestration.scheduling.infrastructure.repositories.sqlalchemy_scheduling import _schedule_to_dto

    query = select(Schedule)
    if target_type in {"automation", "flow"}:
        query = query.where(Schedule.target_type == target_type)
    if automation_ids:
        version_ids = db.scalars(
            select(CatalogAutomationVersionRecord.id).where(CatalogAutomationVersionRecord.automation_id.in_(automation_ids))
        ).all()
        query = query.where(
            or_(
                Schedule.automation_id.in_(automation_ids),
                Schedule.automation_version_id.in_(version_ids) if version_ids else False,
            )
        )
    if flow_ids:
        query = query.where(Schedule.flow_id.in_(flow_ids))
    if owners:
        query = query.where(Schedule.created_by.in_(owners))
    query = query.where(Schedule.archived_at.is_(None)).order_by(Schedule.id.asc()).limit(MAX_SCHEDULES)
    rows = db.scalars(query).all()
    return [_schedule_to_dto(row) for row in rows]


def _load_agent_names(db: Session, execution_ids: set[str]) -> dict[str, str]:
    if not execution_ids:
        return {}
    rows = db.execute(
        select(TaskExecutionRecord.execution_id, AgentRecord.name, ExecutionAttemptRecord.created_at)
        .join(ExecutionAttemptRecord, ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id)
        .join(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
        .where(TaskExecutionRecord.execution_id.in_(execution_ids))
        .order_by(TaskExecutionRecord.execution_id, ExecutionAttemptRecord.created_at.desc())
    ).all()
    result: dict[str, str] = {}
    for execution_id, agent_name, _created_at in rows:
        result.setdefault(execution_id, agent_name)
    return result


def _load_duration_estimates(db: Session, schedules: list[ScheduleDTO]) -> dict[tuple[str, str], tuple[float, str, int]]:
    """Quanto a próxima execução deve levar (ADR-092; aprendida desde 28/12/2026, ADR-098): a mesma estimativa do
    Histórico (regra 12): preparação + itens pelas janelas + encerramento, das últimas execuções que deram certo. Muda a
    cada execução que termina, então o bloco na agenda acompanha. Vale para a automação, em qualquer versão."""
    from modules.telemetry.domain.estimativas import estimar_execucao
    from modules.telemetry.infrastructure.repositories.tempos_das_execucoes import itens_da_proxima, resumos_de_execucoes

    versoes = {int(s.automation_version_id) for s in schedules if s.automation_version_id}
    da_versao: dict[int, int] = {}
    if versoes:
        da_versao = dict(db.execute(select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.automation_id)
                                    .where(CatalogAutomationVersionRecord.id.in_(versoes))).all())
    automacoes = {int(s.automation_id) for s in schedules if s.automation_id} | set(da_versao.values())
    resumos = resumos_de_execucoes(db, sorted(automacoes))
    result: dict[tuple[str, str], tuple[float, str, int]] = {}
    por_automacao: dict[int, tuple[float, str, int]] = {}
    for automation_id in automacoes:
        # Quem roda a lista inteira (o DET): os itens ativos, cada um com o seu tempo (ADR-098).
        estimativa = estimar_execucao(resumos.get(automation_id, []), chaves=itens_da_proxima(db, automation_id))
        if estimativa.segundos is not None:
            por_automacao[automation_id] = (estimativa.segundos, _confidence(estimativa.amostras * 2), estimativa.amostras)
            result[("automation", str(automation_id))] = por_automacao[automation_id]
    for versao, automation_id in da_versao.items():
        if automation_id in por_automacao:
            result[("automation_version", str(versao))] = por_automacao[automation_id]
    return result


def _confidence(count: int) -> str:
    if count >= 8:
        return "high"
    if count >= 3:
        return "medium"
    return "low"


def _load_target_names(db: Session, schedules: list[ScheduleDTO]) -> dict[tuple[str, str], tuple[str, str | None]]:
    result: dict[tuple[str, str], tuple[str, str | None]] = {}

    automation_version_ids = {int(s.automation_version_id) for s in schedules if s.automation_version_id}
    version_to_automation: dict[int, tuple[int, str]] = {}
    if automation_version_ids:
        for row in db.execute(
            select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.automation_id, CatalogAutomationVersionRecord.version).where(
                CatalogAutomationVersionRecord.id.in_(automation_version_ids)
            )
        ).all():
            version_to_automation[row.id] = (row.automation_id, row.version)

    automation_ids = {int(s.automation_id) for s in schedules if s.automation_id}
    automation_ids |= {aid for aid, _ in version_to_automation.values()}
    automation_names: dict[int, str] = {}
    if automation_ids:
        for row in db.execute(select(CatalogAutomationRecord.id, CatalogAutomationRecord.name).where(CatalogAutomationRecord.id.in_(automation_ids))).all():
            automation_names[row.id] = row.name

    for schedule in schedules:
        if schedule.target_type != "automation":
            continue
        version = None
        automation_id = schedule.automation_id
        if schedule.automation_version_id and int(schedule.automation_version_id) in version_to_automation:
            automation_id, version = version_to_automation[int(schedule.automation_version_id)]
        key = ("automation", str(schedule.automation_version_id or schedule.automation_id))
        name = automation_names.get(automation_id, schedule.name or "Automação")
        result[key] = (name, version)

    return result


def _load_responsible_names(db: Session, created_by_values: set[str]) -> dict[str, str]:
    int_ids: dict[int, str] = {}
    for value in created_by_values:
        try:
            int_ids[int(value)] = value
        except (TypeError, ValueError):
            continue
    if not int_ids:
        return {}
    result: dict[str, str] = {}
    for row in db.execute(select(AccessUserRecord.id, AccessUserRecord.name).where(AccessUserRecord.id.in_(int_ids.keys()))).all():
        original = int_ids.get(row.id)
        if original:
            result[original] = row.name
    return result
