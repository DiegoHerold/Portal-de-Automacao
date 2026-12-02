"""Andamento das versões do Portal Biason nos anéis e estado desejado das máquinas (Fase 4)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from modules.fleet.domain.versoes_do_agent import AndamentoDaVersao
from modules.fleet.infrastructure.orm.models import AgentRecord, AgentVersaoRecord, EstadoDesejadoRecord, MachineRecord


@dataclass(frozen=True)
class MaquinaParaOEstado:
    id: str
    nome: str
    tipo: str
    anel: str
    horario_da_pessoa: dict[str, Any] | None
    capacidade: dict[str, Any] | None
    agent_id: str | None
    versao_atual: str | None


@dataclass(frozen=True)
class EstadoGravado:
    machine_id: str
    revisao: int
    documento: dict[str, Any]
    emitido_em: datetime
    revisao_aplicada: int
    andamento: dict[str, Any] | None
    andamento_em: datetime | None


def _andamento(linha: AgentVersaoRecord) -> AndamentoDaVersao:
    return AndamentoDaVersao(versao=linha.versao, vista_em=linha.vista_em, piloto_desde=linha.piloto_desde,
                             promovida_em=linha.promovida_em, promovida_por=linha.promovida_por,
                             pausada_em=linha.pausada_em, pausada_por=linha.pausada_por,
                             motivo_da_pausa=linha.motivo_da_pausa)


def _estado(linha: EstadoDesejadoRecord) -> EstadoGravado:
    return EstadoGravado(machine_id=linha.machine_id, revisao=linha.revisao, documento=dict(linha.documento),
                         emitido_em=linha.emitido_em, revisao_aplicada=linha.revisao_aplicada,
                         andamento=dict(linha.andamento) if linha.andamento else None, andamento_em=linha.andamento_em)


class SqlAlchemyVersoesDoAgent:
    def __init__(self, db: Session) -> None:
        self.db = db

    # -- versões ------------------------------------------------------------------------------
    def andamentos(self) -> dict[str, AndamentoDaVersao]:
        return {linha.versao: _andamento(linha) for linha in self.db.scalars(select(AgentVersaoRecord))}

    def registrar(self, versao: str, agora: datetime) -> AndamentoDaVersao:
        """A versão apareceu válida no projeto: entra no piloto agora (se já estava, nada muda)."""
        linha = self.db.get(AgentVersaoRecord, versao, with_for_update=True)
        if linha is None:
            linha = AgentVersaoRecord(versao=versao, vista_em=agora, piloto_desde=agora)
            self.db.add(linha)
            self.db.flush()
        return _andamento(linha)

    def promover(self, versao: str, em: datetime, por: str | None) -> bool:
        """``False`` se já estava promovida ou o Portal não conhece a versão. À mão, também tira da pausa."""
        linha = self.db.get(AgentVersaoRecord, versao, with_for_update=True)
        if linha is None or (linha.promovida_em is not None and (por is None or linha.pausada_em is None)):
            return False
        if linha.promovida_em is None:
            linha.promovida_em, linha.promovida_por = em, por
        if por is not None:
            linha.pausada_em = linha.pausada_por = linha.motivo_da_pausa = None
        self.db.add(linha)
        self.db.flush()
        return True

    def pausar(self, versao: str, em: datetime, por: str | None, motivo: str) -> bool:
        linha = self.db.get(AgentVersaoRecord, versao, with_for_update=True)
        if linha is None or linha.pausada_em is not None:
            return False
        linha.pausada_em, linha.pausada_por, linha.motivo_da_pausa = em, por, motivo
        self.db.add(linha)
        self.db.flush()
        return True

    def retomar(self, versao: str, em: datetime) -> bool:
        linha = self.db.get(AgentVersaoRecord, versao, with_for_update=True)
        if linha is None or linha.pausada_em is None:
            return False
        linha.pausada_em = linha.pausada_por = linha.motivo_da_pausa = None
        linha.piloto_desde = em
        self.db.add(linha)
        self.db.flush()
        return True

    def maquinas_por_versao(self) -> dict[str, int]:
        """Quantos Agents aprovados (com máquina) estão em cada versão, pelo que contaram ao conectar."""
        linhas = self.db.execute(
            select(AgentRecord.current_version, func.count(AgentRecord.id))
            .where(AgentRecord.identity_status == "aprovada", AgentRecord.machine_id.is_not(None),
                   AgentRecord.current_version.is_not(None))
            .group_by(AgentRecord.current_version)).all()
        return {versao: int(total) for versao, total in linhas}

    # -- máquinas e estado desejado -------------------------------------------------------------
    def maquinas(self, machine_id: str | None = None) -> list[MaquinaParaOEstado]:
        """Máquinas ativas com o Agent aprovado e ligado (se houver um)."""
        consulta = select(MachineRecord).where(MachineRecord.status == "ativa")
        if machine_id is not None:
            consulta = consulta.where(MachineRecord.id == machine_id)
        maquinas = list(self.db.scalars(consulta.order_by(MachineRecord.name)))
        agents: dict[str, AgentRecord] = {}
        if maquinas:
            for agente in self.db.scalars(select(AgentRecord).where(
                    AgentRecord.machine_id.in_([m.id for m in maquinas]), AgentRecord.identity_status == "aprovada",
                    AgentRecord.enabled.is_(True), AgentRecord.revoked_at.is_(None),
                    AgentRecord.administrative_status.in_(("enabled", "active"))).order_by(AgentRecord.approved_at)):
                agents[agente.machine_id] = agente  # o aprovado mais recente fica
        return [MaquinaParaOEstado(id=m.id, nome=m.name, tipo=m.tipo, anel=m.anel, horario_da_pessoa=m.horario_da_pessoa,
                                   capacidade=m.pool_capacity, agent_id=agents[m.id].id if m.id in agents else None,
                                   versao_atual=agents[m.id].current_version if m.id in agents else None)
                for m in maquinas]

    def maquina_do_agent(self, agent_id: str) -> str | None:
        return self.db.scalar(select(AgentRecord.machine_id).where(AgentRecord.id == agent_id))

    def estado(self, machine_id: str, *, travar: bool = False) -> EstadoGravado | None:
        linha = self.db.get(EstadoDesejadoRecord, machine_id, with_for_update=travar or None)
        if linha is None and travar:
            # A primeira revisão ainda não tem linha para travar.
            self.db.execute(select(MachineRecord.id).where(MachineRecord.id == machine_id).with_for_update())
            linha = self.db.get(EstadoDesejadoRecord, machine_id, with_for_update=True)
        return _estado(linha) if linha else None

    def estados(self) -> dict[str, EstadoGravado]:
        return {linha.machine_id: _estado(linha) for linha in self.db.scalars(select(EstadoDesejadoRecord))}

    def gravar_estado(self, machine_id: str, revisao: int, documento: dict[str, Any], emitido_em: datetime) -> None:
        linha = self.db.get(EstadoDesejadoRecord, machine_id, with_for_update=True)
        if linha is None:
            linha = EstadoDesejadoRecord(machine_id=machine_id, revisao=revisao, documento=documento, emitido_em=emitido_em,
                                         revisao_aplicada=0)
        else:
            linha.revisao, linha.documento, linha.emitido_em = revisao, documento, emitido_em
        self.db.add(linha)
        self.db.flush()

    def gravar_andamento(self, machine_id: str, andamento: dict[str, Any], revisao_aplicada: int, agora: datetime) -> None:
        linha = self.db.get(EstadoDesejadoRecord, machine_id, with_for_update=True)
        if linha is None or int(andamento.get("revision_target", linha.revisao)) != linha.revisao:
            return  # a máquina contou o andamento de uma revisão que o Portal não tem mais: nada a guardar
        linha.andamento, linha.andamento_em = andamento, agora
        linha.revisao_aplicada = min(max(int(revisao_aplicada), 0), linha.revisao)
        self.db.add(linha)
        self.db.flush()

    def anel_da_maquina(self, machine_id: str, anel: str) -> None:
        maquina = self.db.get(MachineRecord, machine_id, with_for_update=True)
        if maquina is not None:
            maquina.anel = anel
            self.db.add(maquina)
            self.db.flush()
