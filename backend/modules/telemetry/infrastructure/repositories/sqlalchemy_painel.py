"""Leituras do Painel, da linha do tempo e do Histórico (Fase 5). Só leitura."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from modules.fleet.infrastructure.orm.models import AgentRecord, MachineRecord
from modules.orchestration.domain.parametros import competencia
from modules.orchestration.infrastructure.orm.models import (
    ExecutionAttemptRecord,
    ExecutionItemRecord,
    OrchestrationExecutionRecord,
    TaskExecutionRecord,
)
from modules.telemetry.domain.estimativas import ETAPA_DA_EXECUCAO
from modules.telemetry.infrastructure.orm.models import EstimateSnapshotRecord

FINAIS = ("succeeded", "partially_succeeded", "failed", "cancelled", "timed_out", "lost")
# Os grupos do filtro de situação, iguais aos números do topo do Histórico.
GRUPOS = {"concluidas": ("succeeded", "partially_succeeded"), "com_falha": ("failed", "timed_out", "lost"),
          "canceladas": ("cancelled",)}


def _automacoes(db: Session, versoes: set[int]) -> dict[int, tuple[int, str]]:
    from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord, CatalogAutomationVersionRecord

    if not versoes:
        return {}
    linhas = db.execute(
        select(CatalogAutomationVersionRecord.id, CatalogAutomationRecord.id, CatalogAutomationRecord.name)
        .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
        .where(CatalogAutomationVersionRecord.id.in_(versoes))
    ).all()
    return {v: (a, n) for v, a, n in linhas}


def _condicoes(busca: str | None, automation_id: int | None, permitidas: set[int] | None) -> list[Any]:
    """Os filtros do Histórico na consulta: automação, automações que a pessoa vê e busca por nome ou item."""
    from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord, CatalogAutomationVersionRecord

    def da_automacao(*onde: Any) -> Any:
        return (select(TaskExecutionRecord.id)
                .join(CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == TaskExecutionRecord.automation_version_id)
                .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
                .where(TaskExecutionRecord.execution_id == OrchestrationExecutionRecord.id, *onde)
                .correlate(OrchestrationExecutionRecord).exists())

    condicoes: list[Any] = []
    if automation_id is not None:
        condicoes.append(da_automacao(CatalogAutomationVersionRecord.automation_id == automation_id))
    if permitidas is not None:
        condicoes.append(da_automacao(CatalogAutomationVersionRecord.automation_id.in_(permitidas)))
    termo = (busca or "").strip()
    if termo:
        escapado = termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        padrao = f"%{escapado}%"
        pelo_item = (select(ExecutionItemRecord.id)
                     .where(ExecutionItemRecord.execution_id == OrchestrationExecutionRecord.id,
                            or_(ExecutionItemRecord.item_key.ilike(padrao, escape="\\"),
                                ExecutionItemRecord.label.ilike(padrao, escape="\\")))
                     .correlate(OrchestrationExecutionRecord).exists())
        condicoes.append(or_(da_automacao(CatalogAutomationRecord.name.ilike(padrao, escape="\\")), pelo_item))
    return condicoes


class SqlAlchemyPainelReader:
    def __init__(self, db: Session) -> None:
        self.db = db

    def _itens(self, tarefas: list[str]) -> dict[str, list[dict[str, str | None]]]:
        if not tarefas:
            return {}
        saida: dict[str, list[dict[str, str | None]]] = {}
        for tarefa, chave, rotulo in self.db.execute(
            select(ExecutionItemRecord.task_execution_id, ExecutionItemRecord.item_key, ExecutionItemRecord.label)
            .where(ExecutionItemRecord.task_execution_id.in_(tarefas)).order_by(ExecutionItemRecord.item_key)
        ):
            saida.setdefault(tarefa, []).append({"chave": chave, "rotulo": rotulo})
        return saida

    def maquinas(self) -> list[tuple[str, str]]:
        return [(m.id, m.name) for m in self.db.scalars(
            select(MachineRecord).where(MachineRecord.status == "ativa").order_by(MachineRecord.name))]

    def rodando(self) -> list[dict[str, Any]]:
        """Jobs rodando agora, com a tentativa atual e a máquina."""
        from modules.fleet.infrastructure.orm.models import DirectInstanceRecord

        maquina = func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id)
        linhas = self.db.execute(
            select(TaskExecutionRecord, ExecutionAttemptRecord, maquina, MachineRecord.name, OrchestrationExecutionRecord.created_at,
                   DirectInstanceRecord.last_seen_at, OrchestrationExecutionRecord.input)
            .join(ExecutionAttemptRecord, (ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id)
                  & (ExecutionAttemptRecord.attempt_number == TaskExecutionRecord.current_attempt_number))
            .join(OrchestrationExecutionRecord, OrchestrationExecutionRecord.id == TaskExecutionRecord.execution_id)
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .outerjoin(MachineRecord, MachineRecord.id == maquina)
            .outerjoin(DirectInstanceRecord, (ExecutionAttemptRecord.executor_type == "direct")
                       & (DirectInstanceRecord.id == ExecutionAttemptRecord.executor_id))
            .where(TaskExecutionRecord.status.in_(("running", "cancelling")))
            .order_by(ExecutionAttemptRecord.created_at)
        ).all()
        nomes = _automacoes(self.db, {t.automation_version_id for t, *_ in linhas})
        itens = self._itens([t.id for t, *_ in linhas])
        return [{
            "execucao_id": t.execution_id, "job_id": t.id, "tentativa_id": a.id, "tentativa": a.attempt_number,
            "automation_id": nomes.get(t.automation_version_id, (None, None))[0],
            "automacao": nomes.get(t.automation_version_id, (None, None))[1], "pool": t.pool,
            "modo": a.executor_type, "maquina_id": m, "maquina_nome": nome, "itens": itens.get(t.id, []),
            "desde": a.started_at or a.committed_at or a.created_at, "pedida_em": criada, "job_status": t.status,
            # Modo direto: o último pedido da instância. Antes da tentativa existir não conta.
            "sinal_da_instancia": max(sinal or a.created_at, a.created_at) if a.executor_type == "direct" else None,
            "competencia": competencia(entrada),
        } for t, a, m, nome, criada, sinal, entrada in linhas]

    def tentativas_desde(self, inicio: datetime) -> list[dict[str, Any]]:
        """Tentativas com máquina que tocam a janela: terminaram depois de ``inicio`` ou seguem ativas. A oferta que o
        Agent recusou ou deixou vencer não ocupou a máquina: fica de fora."""
        maquina = func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id)
        comeco = func.coalesce(ExecutionAttemptRecord.started_at, ExecutionAttemptRecord.committed_at,
                               ExecutionAttemptRecord.created_at)
        linhas = self.db.execute(
            select(ExecutionAttemptRecord, TaskExecutionRecord, maquina, comeco)
            .join(TaskExecutionRecord, TaskExecutionRecord.id == ExecutionAttemptRecord.task_execution_id)
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .where(maquina.is_not(None), ExecutionAttemptRecord.status.not_in(("rejected", "expired")),
                   or_(ExecutionAttemptRecord.completed_at.is_(None), ExecutionAttemptRecord.completed_at >= inicio))
            .order_by(comeco)
        ).all()
        nomes = _automacoes(self.db, {t.automation_version_id for _, t, *_ in linhas})
        itens = self._itens([t.id for _, t, *_ in linhas])
        return [{
            "maquina_id": m, "inicio": c, "fim": a.completed_at, "situacao": a.status, "execucao_id": t.execution_id,
            "job_id": t.id, "automation_id": nomes.get(t.automation_version_id, (None, None))[0],
            "automacao": nomes.get(t.automation_version_id, (None, None))[1],
            "itens": [i["chave"] for i in itens.get(t.id, [])], "ativa": a.completed_at is None,
        } for a, t, m, c in linhas]

    def ultimas_execucoes(self, *, machine_id: str | None, varredura: int = 300) -> list[dict[str, Any]]:
        """Execuções mais recentes (rodando ou terminadas), da mais nova, com a automação, as
        máquinas e as chaves dos itens. ``machine_id``: só as que passaram por essa máquina.
        Automação arquivada não entra (não dá para executar de novo)."""
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord, CatalogAutomationVersionRecord

        maquina = func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id)
        quando = func.coalesce(OrchestrationExecutionRecord.completed_at, OrchestrationExecutionRecord.started_at,
                               OrchestrationExecutionRecord.created_at)
        consulta = (
            select(OrchestrationExecutionRecord, TaskExecutionRecord.id, CatalogAutomationRecord.id, CatalogAutomationRecord.name)
            .join(TaskExecutionRecord, TaskExecutionRecord.execution_id == OrchestrationExecutionRecord.id)
            .join(CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == TaskExecutionRecord.automation_version_id)
            .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
            .where(CatalogAutomationRecord.status != "archived")
            .order_by(quando.desc()).limit(varredura))
        if machine_id:
            consulta = consulta.where(TaskExecutionRecord.id.in_(
                select(ExecutionAttemptRecord.task_execution_id)
                .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
                .where(maquina == machine_id)))
        linhas = self.db.execute(consulta).all()
        if not linhas:
            return []
        tarefas = [t for _, t, _, _ in linhas]
        itens = self._itens(tarefas)
        nomes_de_maquina: dict[str, list[str]] = {}
        for tarefa, nome in self.db.execute(
            select(ExecutionAttemptRecord.task_execution_id, MachineRecord.name).distinct()
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .join(MachineRecord, MachineRecord.id == maquina)
            .where(ExecutionAttemptRecord.task_execution_id.in_(tarefas))
        ):
            nomes_de_maquina.setdefault(tarefa, []).append(nome)
        saida: dict[str, dict[str, Any]] = {}
        for e, tarefa, automation_id, nome in linhas:
            atual = saida.get(e.id)
            if atual is None:
                momento = e.completed_at or e.started_at or e.created_at
                atual = saida[e.id] = {"execucao_id": e.id, "status": e.status, "automation_id": automation_id,
                                       "automacao": nome, "quando": momento.isoformat() if momento else None,
                                       "itens": [], "maquinas": [],
                                       "continuada_em": (e.result or {}).get("continuada_em")}
            atual["itens"] += [i["chave"] for i in itens.get(tarefa, []) if i["chave"] not in atual["itens"]]
            atual["maquinas"] += [m for m in nomes_de_maquina.get(tarefa, []) if m not in atual["maquinas"]]
        return list(saida.values())

    def automacoes_ativas(self) -> list[dict[str, Any]]:
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord

        return [{"id": a.id, "nome": a.name, "descricao": a.description} for a in self.db.scalars(
            select(CatalogAutomationRecord).where(CatalogAutomationRecord.status != "archived",
                                                  CatalogAutomationRecord.is_active.is_(True))
            .order_by(CatalogAutomationRecord.name))]

    def resumo(self, *, desde: datetime | None, automation_id: int | None, busca: str | None = None,
               permitidas: set[int] | None = None) -> list[dict[str, Any]]:
        """Execuções terminadas no período: situação, automação e duração (para o resumo do Histórico), com os mesmos
        filtros da lista (menos a situação, que o resumo separa)."""
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

        if permitidas is not None and not permitidas:
            return []
        quando = func.coalesce(OrchestrationExecutionRecord.completed_at, OrchestrationExecutionRecord.created_at)
        consulta = (select(OrchestrationExecutionRecord.id, OrchestrationExecutionRecord.status,
                           func.min(CatalogAutomationVersionRecord.automation_id),
                           OrchestrationExecutionRecord.started_at, OrchestrationExecutionRecord.completed_at)
                    .join(TaskExecutionRecord, TaskExecutionRecord.execution_id == OrchestrationExecutionRecord.id)
                    .join(CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == TaskExecutionRecord.automation_version_id)
                    .where(OrchestrationExecutionRecord.status.in_(FINAIS), *_condicoes(busca, automation_id, permitidas))
                    .group_by(OrchestrationExecutionRecord.id))
        if desde is not None:
            consulta = consulta.where(quando >= desde)
        return [{"status": s, "automation_id": a, "duracao_s": (fim - inicio).total_seconds() if fim and inicio else None}
                for _, s, a, inicio, fim in self.db.execute(consulta)]

    def historico(self, *, busca: str | None, automation_id: int | None, situacao: str | None,
                  antes_de: datetime | None, limite: int, desde: datetime | None = None,
                  permitidas: set[int] | None = None) -> tuple[list[dict[str, Any]], str | None]:
        """Execuções terminadas, da mais recente. Todos os filtros ficam na consulta (28/12/2026): antes, automação e
        busca eram aplicados depois de ler as 120 mais recentes, e uma automação que rodou pouco aparecia vazia.
        ``situacao``: um status ou um grupo (concluidas, com_falha, canceladas). ``permitidas``: as automações em que
        a pessoa vê execuções (``None``: todas)."""
        quando = func.coalesce(OrchestrationExecutionRecord.completed_at, OrchestrationExecutionRecord.created_at)
        consulta = (select(OrchestrationExecutionRecord)
                    .where(OrchestrationExecutionRecord.status.in_(FINAIS))
                    .order_by(quando.desc(), OrchestrationExecutionRecord.id.desc())
                    .limit(limite + 1))
        if situacao:
            consulta = consulta.where(OrchestrationExecutionRecord.status.in_(GRUPOS.get(situacao, (situacao,))))
        if antes_de is not None:
            consulta = consulta.where(quando < antes_de)
        if desde is not None:
            consulta = consulta.where(quando >= desde)
        if permitidas is not None and not permitidas:
            return [], None
        consulta = consulta.where(*_condicoes(busca, automation_id, permitidas))
        execucoes = list(self.db.scalars(consulta))
        mais = len(execucoes) > limite
        execucoes = execucoes[:limite]
        ids = [e.id for e in execucoes]
        if not ids:
            return [], None
        tarefas = list(self.db.scalars(select(TaskExecutionRecord).where(TaskExecutionRecord.execution_id.in_(ids))))
        nomes = _automacoes(self.db, {t.automation_version_id for t in tarefas})
        itens = self._itens([t.id for t in tarefas])
        maquinas = dict(self.db.execute(
            select(TaskExecutionRecord.execution_id, func.string_agg(func.distinct(MachineRecord.name), ", "))
            .join(ExecutionAttemptRecord, ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id)
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .join(MachineRecord, MachineRecord.id == func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id))
            .where(TaskExecutionRecord.execution_id.in_(ids)).group_by(TaskExecutionRecord.execution_id)
        ).all())
        previstos = self._previstos(ids)
        por_execucao: dict[str, list[Any]] = {}
        for t in tarefas:
            por_execucao.setdefault(t.execution_id, []).append(t)
        saida = []
        for e in execucoes:
            suas = por_execucao.get(e.id, [])
            automacao = next((nomes.get(t.automation_version_id) for t in suas if nomes.get(t.automation_version_id)), (None, None))
            chaves = [i for t in suas for i in itens.get(t.id, [])]
            inicio, fim = e.started_at or e.created_at, e.completed_at
            saida.append({
                "execucao_id": e.id, "status": e.status, "automation_id": automacao[0], "automacao": automacao[1],
                "itens": [i["chave"] for i in chaves][:8], "total_itens": len(chaves),
                "maquinas": maquinas.get(e.id), "iniciada_em": inicio.isoformat() if inicio else None,
                "concluida_em": fim.isoformat() if fim else None,
                "duracao_s": (fim - inicio).total_seconds() if fim and inicio else None,
                "previsto_s": previstos.get(e.id), "falha": e.failure_summary, "competencia": competencia(e.input),
            })
        ultima = execucoes[-1]
        cursor = (ultima.completed_at or ultima.created_at).isoformat()
        return saida, (cursor if mais else None)

    def _previstos(self, ids: list[str]) -> dict[str, float | None]:
        """O previsto no início de cada execução: a previsão da execução inteira de cada job (ADR-098; a primeira
        tentativa vale) ou, nas antigas, a soma das etapas. Uma parte sem previsão deixa a execução sem previsto."""
        da_execucao: dict[str, dict[str, Any]] = {}
        etapas: dict[str, list[Any]] = {}
        for execucao_id, tarefa, chave, payload in self.db.execute(
            select(EstimateSnapshotRecord.execution_id, EstimateSnapshotRecord.task_execution_id,
                   EstimateSnapshotRecord.entry_key, EstimateSnapshotRecord.payload)
            .where(EstimateSnapshotRecord.execution_id.in_(ids)).order_by(EstimateSnapshotRecord.created_at)
        ):
            segundos = (payload or {}).get("segundos")
            if (payload or {}).get("etapa") == ETAPA_DA_EXECUCAO:
                da_execucao.setdefault(execucao_id, {}).setdefault(tarefa, segundos)
            else:
                etapas.setdefault(execucao_id, []).append(segundos)
        saida: dict[str, float | None] = {}
        for execucao_id in ids:
            valores = list(da_execucao[execucao_id].values()) if execucao_id in da_execucao else etapas.get(execucao_id)
            saida[execucao_id] = sum(valores) if valores and all(v is not None for v in valores) else None
        return saida
