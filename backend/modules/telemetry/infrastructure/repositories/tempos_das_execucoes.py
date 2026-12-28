"""O tempo de cada execução terminada (regra 12 das estimativas): do início ao fim, as pausas, quantos itens e em
quantas janelas; e, desde 28/12/2026 (ADR-098), a máquina, o tempo de cada item, a preparação e o encerramento. Base
da previsão aprendida: aba "Quanto tempo leva", Agenda, Fila e quanto falta de uma execução rodando."""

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


LIMITE_DO_APRENDIZADO = 25  # as 10 que deram certo saem daqui, mesmo com algumas falhas no meio


def resumos_de_execucoes(db: Session, automation_ids: list[int],
                         limite: int = LIMITE_DO_APRENDIZADO) -> dict[int, list[ResumoDeExecucao]]:
    """As ``limite`` execuções terminadas mais recentes de cada automação, da mais nova para a mais antiga."""
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
    from modules.fleet.infrastructure.orm.models import AgentRecord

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
    pausas: dict[str, list[tuple[str | None, datetime, datetime | None]]] = defaultdict(list)
    for execucao_id, item, inicio, fim in db.execute(
        select(TaskExecutionRecord.execution_id, AttemptPauseRecord.item_key, AttemptPauseRecord.started_at,
               AttemptPauseRecord.ended_at)
        .join(ExecutionAttemptRecord, ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id)
        .join(AttemptPauseRecord, AttemptPauseRecord.execution_attempt_id == ExecutionAttemptRecord.id)
        .where(TaskExecutionRecord.execution_id.in_(ids))
    ):
        pausas[execucao_id].append((item, inicio, fim))
    maquinas: dict[str, str] = {}
    for execucao_id, maquina in db.execute(
        select(TaskExecutionRecord.execution_id, func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id))
        .join(ExecutionAttemptRecord, ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id)
        .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
        .where(TaskExecutionRecord.execution_id.in_(ids))
        .order_by(ExecutionAttemptRecord.created_at)
    ):
        if maquina:
            maquinas[execucao_id] = maquina  # a última tentativa vale
    saida: dict[int, list[ResumoDeExecucao]] = defaultdict(list)
    vistos: set[str] = set()
    for r in linhas:
        if r.execution_id in vistos:  # execução com dois jobs: uma linha só
            continue
        vistos.add(r.execution_id)
        suas = itens.get(r.execution_id, [])
        janelas = itens_ao_mesmo_tempo([(i.item_key, i.started_at, i.completed_at) for i in suas], r.fim) if suas else 1
        todas = pausas.get(r.execution_id, [])
        # Pausa de um item só (o CAPTCHA de uma janela) não para as outras janelas; com uma janela, para tudo.
        gerais = [(a, b) for item, a, b in todas if item is None or janelas == 1]
        _, pausado = duracao_liquida(r.inicio, r.fim, gerais)
        medidas = _medidas_dos_itens(suas, todas, gerais, r.inicio, r.fim)
        saida[r.automation_id].append(ResumoDeExecucao(
            execution_id=r.execution_id, situacao=r.status, inicio=r.inicio, fim=r.fim,
            duracao_s=max((r.fim - r.inicio).total_seconds(), 0.0), pausado_s=pausado,
            itens=len({i.item_key for i in suas}),
            itens_ok=len({i.item_key for i in suas if i.status in ITENS_OK}),
            itens_erro=len({i.item_key for i in suas if i.status in ITENS_ERRO}),
            janelas=janelas, maquina=maquinas.get(r.execution_id), **medidas))
    return dict(saida)


def _medidas_dos_itens(itens: list[ExecutionItemRecord], pausas: list[tuple[str | None, datetime, datetime | None]],
                       gerais: list[tuple[datetime, datetime | None]], inicio: datetime, fim: datetime) -> dict:
    """O tempo de cada item (sem as pausas dele e as gerais), a preparação antes do primeiro item, o trecho dos itens
    e o encerramento depois do último (ADR-098)."""
    if not itens:
        return {}
    por_item: dict[str, float] = defaultdict(float)
    for i in itens:
        if i.completed_at is None:
            continue
        do_item = [(a, b) for item, a, b in pausas if item is None or item == i.item_key]
        liquida, _ = duracao_liquida(i.started_at, i.completed_at, do_item)
        por_item[i.item_key] += liquida  # retomado: as partes somam
    primeiro = max(min(i.started_at for i in itens), inicio)
    ultimo = min(max(i.completed_at or fim for i in itens), fim)
    ultimo = max(ultimo, primeiro)
    return {"antes_s": duracao_liquida(inicio, primeiro, gerais)[0], "itens_s": duracao_liquida(primeiro, ultimo, gerais)[0],
            "depois_s": duracao_liquida(ultimo, fim, gerais)[0], "duracoes": tuple(sorted(por_item.items()))}


def itens_da_proxima(db: Session, automation_id: int) -> list[str] | None:
    """Os itens que a próxima execução vai rodar, quando dá para saber: quem roda a lista inteira (o DET, ADR-097)
    leva todos os ativos. As outras: ``None`` (a previsão usa a mediana das últimas)."""
    from modules.catalog.infrastructure.repositories.sqlalchemy_itens import SqlAlchemyItemRegistry

    registro = SqlAlchemyItemRegistry(db)
    spec = registro.spec(automation_id)
    if spec is None or not (getattr(spec, "together", False) or not getattr(spec, "selectable", True)):
        return None
    return registro.chaves_ativas(automation_id) or None


def nomes_das_maquinas(db: Session, ids: set[str]) -> dict[str, str]:
    from modules.fleet.infrastructure.orm.models import MachineRecord

    if not ids:
        return {}
    return dict(db.execute(select(MachineRecord.id, MachineRecord.name).where(MachineRecord.id.in_(ids))).all())
