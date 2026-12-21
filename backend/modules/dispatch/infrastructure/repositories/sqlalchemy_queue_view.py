"""Leitura do estado da fila e das máquinas, e a trava de tela do modo direto.

Só leitura das tabelas de outros contextos (Orchestration, Fleet, Telemetry, Catalog, Storage);
escrita só na trava (``resource_locks``, que é do Dispatch).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from modules.dispatch.domain.resource_lock import normalize_resource_key
from modules.dispatch.infrastructure.orm.models import ResourceLockRecord
from modules.fleet.domain.versoes_do_agent import exige_implantacao
from modules.fleet.infrastructure.orm.models import (
    AgentRecord,
    DirectInstanceRecord,
    InteractiveSessionSnapshotRecord,
    MachineRecord,
)
from modules.orchestration.infrastructure.orm.models import (
    ExecutionAttemptRecord,
    ExecutionItemRecord,
    OrchestrationExecutionRecord,
    TaskExecutionRecord,
)

ATIVAS = ("offered", "accepted", "committed", "preparing", "running", "cancel_requested")
from modules.dispatch.domain.comunicacao import SEM_COMUNICACAO

SINAL_DIRETO = SEM_COMUNICACAO  # sem sinal por isso, a execução direta é cancelada
ESCOPO_TELA = "maquina_tela"
TRAVA_DO_DESPACHO = 7_917_001  # pg_advisory_xact_lock do despacho da fila


def chave_tela(machine_id: str) -> str:
    return f"machine:{machine_id}:screen"


@dataclass
class MaquinaLida:
    id: str
    nome: str
    capacidade: dict[str, int]
    agentes: list[dict[str, Any]] = field(default_factory=list)       # online, habilitado, sessão bloqueada
    diretas: list[dict[str, Any]] = field(default_factory=list)       # automation_id, status, com sinal
    rodando: list[dict[str, Any]] = field(default_factory=list)       # job_id, pool, tentativa, desde
    perdido: bool = False


class SqlAlchemyQueueReader:
    def __init__(self, db: Session) -> None:
        self.db = db

    def jobs_na_fila(self) -> list[dict[str, Any]]:
        linhas = self.db.execute(
            select(TaskExecutionRecord, OrchestrationExecutionRecord.created_at)
            .join(OrchestrationExecutionRecord, OrchestrationExecutionRecord.id == TaskExecutionRecord.execution_id)
            .where(TaskExecutionRecord.status == "queued", TaskExecutionRecord.enqueue_batch_id.is_not(None))
        ).all()
        saida = []
        for tarefa, criada in linhas:
            itens = self.db.execute(
                select(ExecutionItemRecord.item_key, ExecutionItemRecord.label, ExecutionItemRecord.work_signature)
                .where(ExecutionItemRecord.task_execution_id == tarefa.id).order_by(ExecutionItemRecord.item_key)
            ).all()
            saida.append({"tarefa": tarefa, "lote_criado": criada,
                          "itens": [{"chave": k, "rotulo": r, "assinatura": a} for k, r, a in itens]})
        return saida

    def maquinas(self, agora: datetime) -> list[MaquinaLida]:
        maquinas = {m.id: MaquinaLida(m.id, m.name, dict(m.pool_capacity or {}))
                    for m in self.db.scalars(select(MachineRecord).where(MachineRecord.status == "ativa"))}
        for agente in self.db.scalars(select(AgentRecord).where(AgentRecord.machine_id.is_not(None))):
            if agente.machine_id not in maquinas:
                continue
            sessao = self.db.scalar(select(InteractiveSessionSnapshotRecord.locked)
                                    .where(InteractiveSessionSnapshotRecord.agent_id == agente.id)
                                    .order_by(InteractiveSessionSnapshotRecord.observed_at.desc()).limit(1))
            maquinas[agente.machine_id].agentes.append({
                "id": agente.id, "online": agente.connectivity_status == "online",
                "habilitado": bool(agente.enabled) and agente.administrative_status in ("enabled", "active")
                and agente.identity_status == "aprovada",
                "bloqueada": bool(sessao), "manutencao": agente.administrative_status in ("maintenance", "manutencao")})
        for instancia in self.db.scalars(select(DirectInstanceRecord).where(DirectInstanceRecord.machine_id.is_not(None))):
            if instancia.machine_id not in maquinas:
                continue
            maquinas[instancia.machine_id].diretas.append({
                "id": instancia.id, "automation_id": instancia.automation_id, "status": instancia.status,
                "com_sinal": instancia.last_seen_at is not None and instancia.last_seen_at >= agora - SINAL_DIRETO})
        maquina_da_tentativa = func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id)
        ativos = self.db.execute(
            select(ExecutionAttemptRecord, TaskExecutionRecord, maquina_da_tentativa)
            .join(TaskExecutionRecord, TaskExecutionRecord.id == ExecutionAttemptRecord.task_execution_id)
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .where(ExecutionAttemptRecord.status.in_(ATIVAS))
        ).all()
        for tentativa, tarefa, maquina_id in ativos:
            if maquina_id in maquinas:
                maquinas[maquina_id].rodando.append({
                    "job_id": tarefa.id, "execution_id": tarefa.execution_id, "tentativa_id": tentativa.id,
                    "pool": tarefa.pool or (tarefa.requirements_snapshot or {}).get("execution_mode") or "background",
                    "desde": tentativa.started_at or tentativa.committed_at or tentativa.created_at})
        perdidos = self.db.execute(
            select(func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id))
            .join(TaskExecutionRecord, TaskExecutionRecord.id == ExecutionAttemptRecord.task_execution_id)
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .where(TaskExecutionRecord.status == "lost",
                   ExecutionAttemptRecord.attempt_number == TaskExecutionRecord.current_attempt_number)
        ).scalars().all()
        for maquina_id in perdidos:
            if maquina_id in maquinas:
                maquinas[maquina_id].perdido = True
        return list(maquinas.values())

    def politica_de_despacho(self, automation_id: int | None) -> tuple[tuple[str, ...] | None, str]:
        """As máquinas habilitadas da automação, na ordem de preferência, e o modo quando a preferencial está
        indisponível (``proxima`` ou ``aguardar``). Sem lista gravada: ``None`` (qualquer máquina que sirva); com
        lista e nenhuma habilitada: ``()`` (o job espera).

        Em sincronia com Máquinas: a máquina que recebeu a automação depois (Distribuir, instância direta) e ainda
        não está na lista entra no fim, pelo nome. A desabilitada fica de fora."""
        from modules.dispatch.infrastructure.orm.models import MaquinaDoDespachoRecord, PoliticaDeDespachoRecord
        from modules.fleet.infrastructure.preparos import maquinas_da_automacao

        if automation_id is None:
            return None, "proxima"
        linhas = self.db.execute(
            select(MaquinaDoDespachoRecord.machine_id, MaquinaDoDespachoRecord.habilitada)
            .join(MachineRecord, MachineRecord.id == MaquinaDoDespachoRecord.machine_id)
            .where(MaquinaDoDespachoRecord.automation_id == automation_id, MachineRecord.status == "ativa")
            .order_by(MaquinaDoDespachoRecord.ordem, MaquinaDoDespachoRecord.machine_id)).all()
        modo = self.db.scalar(select(PoliticaDeDespachoRecord.quando_indisponivel)
                              .where(PoliticaDeDespachoRecord.automation_id == automation_id)) or "proxima"
        if not linhas:
            return None, modo
        gravadas = {m for m, _ in linhas}
        com_ela = dict(maquinas_da_automacao(self.db, automation_id))
        for machine_id, nome in self.db.execute(
                select(MachineRecord.id, MachineRecord.name)
                .join(DirectInstanceRecord, DirectInstanceRecord.machine_id == MachineRecord.id)
                .where(DirectInstanceRecord.automation_id == automation_id, DirectInstanceRecord.status == "aprovada")):
            com_ela.setdefault(machine_id, nome)
        novas = sorted((nome, m) for m, nome in com_ela.items() if m not in gravadas)
        return tuple(m for m, habilitada in linhas if habilitada) + tuple(m for _, m in novas), modo

    def travar_despacho(self) -> None:
        """Um despacho por vez no Portal todo (até o fim da transação): duas rodadas juntas não entregam o mesmo
        job nem a mesma vaga."""
        from sqlalchemy import text

        self.db.execute(text("SELECT pg_advisory_xact_lock(:chave)"), {"chave": TRAVA_DO_DESPACHO})

    def automation_name(self, automation_id: int | None) -> str | None:
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord

        if not automation_id:
            return None
        return self.db.scalar(select(CatalogAutomationRecord.name).where(CatalogAutomationRecord.id == automation_id))

    def jobs_perdidos(self) -> list[dict[str, Any]]:
        maquina = func.coalesce(ExecutionAttemptRecord.machine_id, AgentRecord.machine_id)
        linhas = self.db.execute(
            select(TaskExecutionRecord, maquina, MachineRecord.name)
            .join(ExecutionAttemptRecord, (ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id)
                  & (ExecutionAttemptRecord.attempt_number == TaskExecutionRecord.current_attempt_number))
            .outerjoin(AgentRecord, AgentRecord.id == ExecutionAttemptRecord.agent_id)
            .outerjoin(MachineRecord, MachineRecord.id == maquina)
            .where(TaskExecutionRecord.status == "lost")
        ).all()
        return [{"tarefa": t, "maquina_id": m, "maquina_nome": n} for t, m, n in linhas]

    def descrever_job(self, job_id: str) -> tuple[int | None, list[str]]:
        """Automação e itens de um job (para nomear quem segura a fila)."""
        tarefa = self.db.get(TaskExecutionRecord, job_id)
        if tarefa is None:
            return None, []
        itens = self.db.scalars(select(ExecutionItemRecord.item_key)
                                .where(ExecutionItemRecord.task_execution_id == job_id)
                                .order_by(ExecutionItemRecord.item_key)).all()
        return self.automation_id(tarefa.automation_version_id), list(itens)

    def automation_id(self, automation_version_id: int) -> int | None:
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

        return self.db.scalar(select(CatalogAutomationVersionRecord.automation_id)
                              .where(CatalogAutomationVersionRecord.id == automation_version_id))

    def maquinas_sem_os_dados(self, automation_id: int | None, automation_version_id: int) -> frozenset[str]:
        """Máquinas que não executam esta automação pelos dados (ADR-071): bloqueadas (transferência, migração,
        manutenção), a antiga principal e a cópia independente (a automação com dados executa só na principal ou em
        quem usa o banco dela; decisão de 11/12/2026). Sem isso o Agent recusaria a oferta e o job voltaria a ela.
        Versão que não declara persistência roda em qualquer máquina, mesmo que uma anterior tenha deixado os papéis."""
        if automation_id is None:
            return frozenset()
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
        from modules.storage.dados.dominio import ler_declaracao
        from modules.storage.dados.modelos import ConjuntoDeDadosRecord, MaquinaDoConjuntoRecord

        manifesto = self.db.scalar(select(CatalogAutomationVersionRecord.manifest)
                                   .where(CatalogAutomationVersionRecord.id == automation_version_id))
        if ler_declaracao(manifesto, "") is None:
            return frozenset()

        linhas = self.db.scalars(
            select(MaquinaDoConjuntoRecord.machine_id)
            .join(ConjuntoDeDadosRecord, ConjuntoDeDadosRecord.id == MaquinaDoConjuntoRecord.conjunto_id)
            .where(ConjuntoDeDadosRecord.automation_id == automation_id,
                   or_(MaquinaDoConjuntoRecord.bloqueio.is_not(None),
                       MaquinaDoConjuntoRecord.papel.in_(("antiga_principal", "copia")))))
        return frozenset(linhas)

    def maquinas_sem_a_versao(self, automation_version_id: int) -> frozenset[str]:
        """Máquinas cujo Agent recusaria esta versão (``IMPLANTACAO_PENDENTE``): do Agent 0.5.0 em diante, nenhuma versão
        roda antes de a implantação terminar na máquina (ADR-063). Pronta: o último relatório da implantação diz
        ``disponivel`` ou o último andamento do estado desejado diz ``ok``. Agent mais antigo, automação externa e
        pasta local não passam por isso."""
        from modules.catalog.infrastructure.orm.models import PublicacaoRecord
        from modules.fleet.infrastructure.orm.models import EstadoDesejadoRecord, ImplantacaoDeMaquinaRecord

        versao = self.db.execute(
            select(PublicacaoRecord.chave, PublicacaoRecord.versao)
            .where(PublicacaoRecord.automation_version_id == automation_version_id, PublicacaoRecord.tipo == "automacao",
                   PublicacaoRecord.package_id.is_not(None))).first()
        if versao is None:
            return frozenset()
        # O Agent só exige a implantação depois de receber um estado desejado com o recurso (``RecursosDoPortal``).
        andamentos = {linha.machine_id: linha.andamento or {} for linha in self.db.execute(
            select(EstadoDesejadoRecord.machine_id, EstadoDesejadoRecord.andamento, EstadoDesejadoRecord.documento,
                   AgentRecord.current_version)
            .join(AgentRecord, AgentRecord.machine_id == EstadoDesejadoRecord.machine_id)
            .where(AgentRecord.revoked_at.is_(None), AgentRecord.enabled.is_(True)))
            if exige_implantacao(linha.current_version) and "implantacao" in ((linha.documento or {}).get("recursos") or [])}
        exigem = set(andamentos)
        if not exigem:
            return frozenset()
        prontas = set(self.db.scalars(
            select(ImplantacaoDeMaquinaRecord.machine_id)
            .where(ImplantacaoDeMaquinaRecord.machine_id.in_(exigem), ImplantacaoDeMaquinaRecord.chave == versao.chave,
                   ImplantacaoDeMaquinaRecord.versao == versao.versao, ImplantacaoDeMaquinaRecord.situacao == "disponivel")))
        for machine_id, andamento in andamentos.items():
            if any(isinstance(i, dict) and i.get("kind") == "automation" and i.get("key") == versao.chave
                   and i.get("version") == versao.versao and i.get("state") == "ok"
                   for i in andamento.get("items") or []):
                prontas.add(machine_id)
        return frozenset(exigem - prontas)

    def savepoint(self) -> Any:
        return self.db.begin_nested()

    def tentar_trava_de_tela(self, *, lock_id: str, machine_id: str, attempt_id: str, agora: datetime,
                             validade: timedelta) -> bool:
        """Uma trava de tela por máquina, nos dois modos. O índice único resolve a corrida."""
        chave = chave_tela(machine_id)
        criada = self.db.execute(insert(ResourceLockRecord).values(
            id=lock_id, resource_key=chave, normalized_key=normalize_resource_key(chave), scope=ESCOPO_TELA,
            agent_id=None, machine_id=machine_id, execution_attempt_id=attempt_id, status="active",
            acquired_at=agora, expires_at=agora + validade,
        ).on_conflict_do_nothing().returning(ResourceLockRecord.id)).scalar_one_or_none()
        return criada is not None

    def tela_ocupada(self, machine_id: str) -> bool:
        chave = normalize_resource_key(chave_tela(machine_id))
        return self.db.scalar(select(func.count(ResourceLockRecord.id)).where(
            ResourceLockRecord.scope == ESCOPO_TELA, ResourceLockRecord.normalized_key == chave,
            ResourceLockRecord.status == "active")) > 0

    def em_andamento(self) -> int:
        """Jobs ocupando vaga: com tentativa ativa, ou liberados a um Agent e ainda sem tentativa."""
        ativa = (select(ExecutionAttemptRecord.id)
                 .where(ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id,
                        ExecutionAttemptRecord.status.in_(ATIVAS)).exists())
        return int(self.db.scalar(select(func.count()).select_from(TaskExecutionRecord).where(
            or_(TaskExecutionRecord.status == "ready", ativa))) or 0)

    def ready_sem_tentativa(self) -> list[Any]:
        """Jobs da fila liberados para um Agent que não chegou a aceitar (recusou ou saiu)."""
        ativa = (select(ExecutionAttemptRecord.id)
                 .where(ExecutionAttemptRecord.task_execution_id == TaskExecutionRecord.id,
                        ExecutionAttemptRecord.status.in_(ATIVAS)).exists())
        return list(self.db.scalars(select(TaskExecutionRecord).where(
            TaskExecutionRecord.status == "ready", TaskExecutionRecord.enqueue_batch_id.is_not(None),
            TaskExecutionRecord.last_scheduling_failure.is_not(None), ~ativa)))

    def tentativas_diretas_sem_sinal(self, agora: datetime) -> list[tuple[str, str]]:
        """(tentativa, job) do modo direto rodando numa instância que parou de dar sinal."""
        limite = agora - SINAL_DIRETO
        return [(a, t) for a, t in self.db.execute(
            select(ExecutionAttemptRecord.id, ExecutionAttemptRecord.task_execution_id)
            .join(DirectInstanceRecord, DirectInstanceRecord.id == ExecutionAttemptRecord.executor_id)
            .where(ExecutionAttemptRecord.executor_type == "direct", ExecutionAttemptRecord.status.in_(ATIVAS),
                   or_(DirectInstanceRecord.last_seen_at.is_(None), DirectInstanceRecord.last_seen_at < limite),
                   ExecutionAttemptRecord.created_at < limite)
        ).all()]
