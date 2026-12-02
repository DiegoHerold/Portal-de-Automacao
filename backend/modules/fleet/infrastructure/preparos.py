"""Vínculos persistentes entre uma versão assinada e as máquinas que devem prepará-la."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from modules.catalog.infrastructure.orm.models import (
    CatalogAutomationRecord,
    CatalogAutomationVersionRecord,
    PublicacaoRecord,
    RuntimeVersionRecord,
)
from modules.fleet.infrastructure.orm.models import AgentRecord, EstadoDesejadoRecord, MachineRecord, PreparoDeAutomacaoRecord

MAXIMO_POR_MAQUINA = 200  # desired-state/v1
MAXIMO_POR_ENVIO = 100


def _agente_aprovado():
    return exists().where(AgentRecord.machine_id == MachineRecord.id, AgentRecord.enabled.is_(True),
                          AgentRecord.identity_status == "aprovada", AgentRecord.revoked_at.is_(None),
                          AgentRecord.administrative_status.in_(("enabled", "active")))


def _versoes_ativas():
    return (select(PreparoDeAutomacaoRecord.machine_id, PublicacaoRecord.chave, PublicacaoRecord.versao,
                   PublicacaoRecord.package_id, PreparoDeAutomacaoRecord.python)
            .select_from(PreparoDeAutomacaoRecord)
            .join(CatalogAutomationVersionRecord,
                  CatalogAutomationVersionRecord.id == PreparoDeAutomacaoRecord.automation_version_id)
            .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
            .join(PublicacaoRecord, PublicacaoRecord.automation_version_id == CatalogAutomationVersionRecord.id)
            .join(RuntimeVersionRecord, RuntimeVersionRecord.id == CatalogAutomationVersionRecord.runtime_version_id)
            .where(CatalogAutomationVersionRecord.status == "published", CatalogAutomationRecord.is_active.is_(True),
                   CatalogAutomationRecord.status != "archived", PublicacaoRecord.tipo == "automacao",
                   PublicacaoRecord.package_id.is_not(None), RuntimeVersionRecord.status == "published"))


def itens_desejados(db: Session, machine_id: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    consulta = _versoes_ativas().where(PreparoDeAutomacaoRecord.machine_id == machine_id)
    linhas = db.execute(consulta.order_by(PublicacaoRecord.chave, PublicacaoRecord.versao)).all()
    automacoes = [{"key": linha.chave, "version": linha.versao, "kind": "A", "direct_mode_active": False}
                  for linha in linhas]
    # Cada pacote fixa o próprio Python. O documento resume até 20 versões, limite do contrato.
    runtimes = [{"key": "python", "version": python} for python in sorted({l.python for l in linhas if l.python})[:20]]
    return automacoes, runtimes


def pacote_atribuido(db: Session, machine_id: str, agent_id: str, chave: str, versao: str) -> str | None:
    consulta = (_versoes_ativas().join(MachineRecord, MachineRecord.id == PreparoDeAutomacaoRecord.machine_id)
                .join(AgentRecord, AgentRecord.machine_id == MachineRecord.id)
                .where(MachineRecord.id == machine_id, MachineRecord.status == "ativa", AgentRecord.id == agent_id,
                       PublicacaoRecord.chave == chave, PublicacaoRecord.versao == versao))
    linha = db.execute(consulta).first()
    return linha.package_id if linha else None


def conferir_destinos(db: Session, destinos: Any, version_id: int, *, travar: bool = False) -> list[str]:
    if (not isinstance(destinos, list) or len(destinos) > MAXIMO_POR_ENVIO
            or any(not isinstance(m, str) or not 1 <= len(m) <= 80 for m in destinos)):
        raise ValueError(f"Escolha até {MAXIMO_POR_ENVIO} máquinas por envio.")
    ids = sorted(set(destinos))
    if not ids:
        return ids
    consulta = (select(MachineRecord.id).where(MachineRecord.id.in_(ids), MachineRecord.status == "ativa",
                                             _agente_aprovado()).order_by(MachineRecord.id))
    if travar:
        consulta = consulta.with_for_update(of=MachineRecord)
    if list(db.scalars(consulta)) != ids:
        raise ValueError("Uma das máquinas selecionadas está indisponível ou não tem Agent aprovado.")
    ocupadas = db.execute(
        select(PreparoDeAutomacaoRecord.machine_id, func.count())
        .where(PreparoDeAutomacaoRecord.machine_id.in_(ids), PreparoDeAutomacaoRecord.automation_version_id != version_id)
        .group_by(PreparoDeAutomacaoRecord.machine_id).having(func.count() >= MAXIMO_POR_MAQUINA)
    ).first()
    if ocupadas:
        raise ValueError(f"Uma das máquinas atingiu o limite de {MAXIMO_POR_MAQUINA} versões vinculadas.")
    return ids


def gravar_destinos(db: Session, version_id: int, destinos: list[str], python: str | None) -> set[str]:
    """Troca os vínculos da versão. A transação que chamou esta função publica e guarda a auditoria."""
    anterior = set(db.scalars(select(PreparoDeAutomacaoRecord.machine_id)
                             .where(PreparoDeAutomacaoRecord.automation_version_id == version_id)))
    novos = set(destinos)
    retirados = anterior - novos
    if retirados:
        db.execute(delete(PreparoDeAutomacaoRecord).where(PreparoDeAutomacaoRecord.automation_version_id == version_id,
                                                        PreparoDeAutomacaoRecord.machine_id.in_(retirados)))
    adicionados = novos - anterior
    if adicionados:
        db.execute(insert(PreparoDeAutomacaoRecord).values(
            [{"machine_id": m, "automation_version_id": version_id, "python": python}
             for m in sorted(adicionados)]).on_conflict_do_nothing())
    return anterior


def visao_dos_destinos(db: Session, version_id: int) -> list[dict[str, Any]]:
    publicacao = db.scalar(select(PublicacaoRecord).where(PublicacaoRecord.automation_version_id == version_id))
    vinculo = exists().where(PreparoDeAutomacaoRecord.machine_id == MachineRecord.id,
                            PreparoDeAutomacaoRecord.automation_version_id == version_id)
    elegivel = (MachineRecord.status == "ativa") & _agente_aprovado()
    consulta = (select(MachineRecord.id, MachineRecord.name, vinculo.label("vinculada"), EstadoDesejadoRecord,
                       elegivel.label("elegivel"))
                .outerjoin(EstadoDesejadoRecord, EstadoDesejadoRecord.machine_id == MachineRecord.id)
                .where(elegivel | vinculo)
                .order_by(MachineRecord.name, MachineRecord.id))
    resposta = []
    for chave, nome, vinculada, estado, elegivel in db.execute(consulta):
        andamento = (estado.andamento or {}) if estado else {}
        if estado and andamento.get("revision_target") != estado.revisao:
            andamento = {}
        item = next((i for i in andamento.get("items", []) if publicacao and i.get("kind") == "automation"
                     and i.get("key") == publicacao.chave and i.get("version") == publicacao.versao), None)
        estado_item = (item or {}).get("state", "aguardando") if elegivel else "indisponivel"
        resposta.append({"id": chave, "nome": nome, "vinculada": vinculada, "elegivel": elegivel,
                         "estado": estado_item if vinculada else None,
                         "erro": (item or {}).get("error_code") if vinculada else None})
    return resposta
