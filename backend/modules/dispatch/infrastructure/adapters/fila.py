"""Montagem da fila com as dependências reais (casos de uso de Orchestration e Telemetry)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from modules.dispatch.application.use_cases.queue import DespacharFila, MontarFila, VerFila
from modules.dispatch.infrastructure.repositories import SqlAlchemyAutomationVersionReader, SqlAlchemyResourceLockRepository
from modules.dispatch.infrastructure.repositories.sqlalchemy_queue_view import SqlAlchemyQueueReader
from modules.governance.infrastructure.limites import ler_limite
from modules.orchestration.application.use_cases.direct import StartDirectAttempt
from modules.orchestration.application.use_cases.queue import (
    ContinuarExecucao,
    DecidirJobPerdido,
    EncerrarTentativaDireta,
    EnfileirarExecucao,
    EsperaNaFila,
    MarcarTentativasDiretasPerdidas,
    PararExecucao,
)
from modules.orchestration.infrastructure.adapters import build_orchestration_adapters
from modules.orchestration.infrastructure.repositories.sqlalchemy_queue import SqlAlchemyQueueStore
from modules.telemetry.application.use_cases.estimates import QueueEstimates
from modules.telemetry.infrastructure.adapters import build_telemetry_adapters


@dataclass(frozen=True)
class Fila:
    ver: VerFila
    despachar: DespacharFila
    enfileirar: EnfileirarExecucao
    decidir_perdido: DecidirJobPerdido
    marcar_perdidos: MarcarTentativasDiretasPerdidas
    reader: SqlAlchemyQueueReader
    store: SqlAlchemyQueueStore
    tasks: object
    transaction: object


def build_fila(db: Session) -> Fila:
    orch = build_orchestration_adapters(db)
    telemetry = build_telemetry_adapters(db)
    reader = SqlAlchemyQueueReader(db)
    store = SqlAlchemyQueueStore(db)
    locks = SqlAlchemyResourceLockRepository(db)

    def tentativa_mais_recente(job_id: str) -> str | None:
        tentativa = store.last_attempt(job_id)
        return tentativa.id if tentativa is not None else None

    estimativas = QueueEstimates(telemetry.steps, telemetry.manifests, telemetry.items.plans, tentativa_mais_recente)
    montar = MontarFila(reader, estimativas.estimar_job, estimativas.restante, estimativas.nomes_das_etapas)
    iniciar = StartDirectAttempt(orch.tasks, orch.attempts, orch.executions)
    # Publicação assinada (27/11/2026): o Catalog diz se a versão pode ir a um Agent.
    conferir_publicacao = SqlAlchemyAutomationVersionReader(db).publicacao_recusada

    def prazo_na_fila() -> int:
        return ler_limite(db, "queue.max_idle_seconds")

    def iniciar_direta(**kwargs) -> object:
        return iniciar.execute(package_id=None, **kwargs)

    return Fila(
        ver=VerFila(montar, conferir_publicacao, prazo_na_fila),
        despachar=DespacharFila(montar, reader, orch.tasks, iniciar_direta, orch.transaction,
                                limite_simultaneas=lambda: ler_limite(db, "execution.max_concurrent"),
                                conferir_publicacao=conferir_publicacao, prazo_na_fila=prazo_na_fila,
                                prazos=EsperaNaFila(orch.executions, orch.tasks, store)),
        enfileirar=EnfileirarExecucao(orch.executions, orch.automation_versions, store),
        decidir_perdido=DecidirJobPerdido(orch.tasks, store, locks),
        marcar_perdidos=MarcarTentativasDiretasPerdidas(reader.tentativas_diretas_sem_sinal, build_encerrar(db)),
        reader=reader,
        store=store,
        tasks=orch.tasks,
        transaction=orch.transaction,
    )


def build_encerrar(db: Session) -> EncerrarTentativaDireta:
    from modules.dispatch.infrastructure.repositories.sqlalchemy_job_tokens import SqlAlchemyDirectDeliveryReader

    orch = build_orchestration_adapters(db)
    return EncerrarTentativaDireta(orch.executions, orch.tasks, orch.attempts, SqlAlchemyResourceLockRepository(db),
                                   SqlAlchemyDirectDeliveryReader(db).revogar_tokens)


def build_parar(db: Session, cancelar_no_agent: Callable[[str, str | None], object]) -> PararExecucao:
    """``cancelar_no_agent``: o cancelamento que já existia para o modo agente (faz o próprio commit)."""
    from modules.dispatch.infrastructure.repositories.sqlalchemy_job_tokens import SqlAlchemyDirectCommandStore

    orch = build_orchestration_adapters(db)
    return PararExecucao(orch.executions, orch.tasks, SqlAlchemyQueueStore(db), SqlAlchemyDirectCommandStore(db),
                         SqlAlchemyResourceLockRepository(db), cancelar_no_agent)


def build_continuar(db: Session) -> ContinuarExecucao:
    orch = build_orchestration_adapters(db)
    passos = build_telemetry_adapters(db).steps

    def etapas_concluidas(execution_id: str) -> dict[str, list[str]]:
        """Etapas que terminaram ok em cada item (lidas da Telemetry, só leitura)."""
        saida: dict[str, list[str]] = {}
        for run in passos.for_execution(execution_id):
            if run.status == "ok" and run.item_key and run.step_key not in saida.get(run.item_key, []):
                saida.setdefault(run.item_key, []).append(run.step_key)
        return saida

    store = SqlAlchemyQueueStore(db)
    return ContinuarExecucao(orch.executions, orch.tasks, store,
                             EnfileirarExecucao(orch.executions, orch.automation_versions, store), etapas_concluidas)


def prever_agendados(db: Session, agora: Any, pedidos: list[dict[str, Any]]) -> dict[str, Any]:
    """Para a Agenda: ``pedidos`` com ``{id, automation_id, version_id (ou None: a publicada mais nova), estimativa_s,
    quando}``. Devolve ``{id: Previsao}`` (início e término depois da fila de agora e das agendadas antes)."""
    from sqlalchemy import select

    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
    from modules.dispatch.domain.policies import required_pool_for_execution_mode

    if not pedidos:
        return {}
    automacoes = {p["automation_id"] for p in pedidos}
    versoes: dict[int, tuple[int, dict]] = {}
    mais_nova: dict[int, int] = {}
    for vid, aid, status, manifesto in db.execute(
        select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.automation_id,
               CatalogAutomationVersionRecord.status, CatalogAutomationVersionRecord.manifest)
        .where(CatalogAutomationVersionRecord.automation_id.in_(automacoes))
        .order_by(CatalogAutomationVersionRecord.published_at.asc().nulls_first(), CatalogAutomationVersionRecord.id.asc())
    ):
        versoes[vid] = (aid, manifesto if isinstance(manifesto, dict) else {})
        if status == "published":
            mais_nova[aid] = vid
    prontos = []
    for p in pedidos:
        vid = p.get("version_id") or mais_nova.get(p["automation_id"])
        manifesto = versoes.get(vid, (None, {}))[1] if vid else {}
        execucao = manifesto.get("execution") if isinstance(manifesto.get("execution"), dict) else {}
        prontos.append({**p, "version_id": vid,
                        "pool": required_pool_for_execution_mode(str(execucao.get("mode") or "background"))})
    return build_fila(db).ver.agendados(agora, prontos)
