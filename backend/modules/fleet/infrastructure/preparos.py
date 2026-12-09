"""Vínculos persistentes entre uma versão assinada e as máquinas que devem prepará-la.

Fase 3 (09/12/2026): cada versão que declara programas ou acessos no ``automation.yaml`` leva ``requisitos`` no
estado desejado, com as regras do catálogo de componentes. O ``agent.desired_state`` inteiro cabe no limite do
contrato (64 KB): se não couber, ganham os requisitos primeiro as versões que a máquina ainda não contou prontas.
"""

from __future__ import annotations

import json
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
# O envelope, o comando e o resto do documento (agente, horário, runtimes) cabem folgados nisto.
FOLGA_DO_ESTADO_DESEJADO = 4096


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


def _tamanho(valor: Any) -> int:
    return len(json.dumps(valor, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def componentes_conhecidos(db: Session) -> dict[str, Any]:
    """O catálogo de componentes (Catalog) como o Fleet usa: ``{chave: ComponenteConhecido}``."""
    from modules.catalog.infrastructure.repositories.sqlalchemy_componentes import SqlAlchemyComponentes
    from modules.fleet.domain.requisitos import ComponenteConhecido

    return {c["chave"]: ComponenteConhecido(chave=c["chave"], nome=c["nome"],
                                            regras=tuple(dict(r) for r in c["regras"] if isinstance(r, dict)),
                                            instalacao=c["instalacao"], instrucoes=c["instrucoes"], ativo=c["ativo"])
            for c in SqlAlchemyComponentes(db).para_deteccao()}


def _prontas_no_andamento(db: Session, machine_id: str) -> set[tuple[str, str]]:
    estado = db.get(EstadoDesejadoRecord, machine_id)
    andamento = (estado.andamento or {}) if estado is not None else {}
    return {(i.get("key"), i.get("version")) for i in andamento.get("items") or []
            if isinstance(i, dict) and i.get("kind") == "automation" and i.get("state") == "ok"}


def itens_desejados(db: Session, machine_id: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    from modules.fleet.domain.requisitos import requisitos_para_o_agent
    from modules.shared.infrastructure.contracts import catalog

    consulta = (_versoes_ativas().add_columns(CatalogAutomationVersionRecord.manifest)
                .where(PreparoDeAutomacaoRecord.machine_id == machine_id))
    linhas = db.execute(consulta.order_by(PublicacaoRecord.chave, PublicacaoRecord.versao)).all()
    automacoes = [{"key": linha.chave, "version": linha.versao, "kind": "A", "direct_mode_active": False}
                  for linha in linhas]
    # Cada pacote fixa o próprio Python. O documento resume até 20 versões, limite do contrato.
    runtimes = [{"key": "python", "version": python} for python in sorted({l.python for l in linhas if l.python})[:20]]
    # Requisitos (Fase 3): só das versões que declaram algo; a ordem dos itens não muda (o documento só muda quando
    # o conteúdo muda), só quem ganha os requisitos quando não cabem todos.
    declaram = [(i, linha.manifest) for i, linha in enumerate(linhas)
                if isinstance(linha.manifest, dict) and isinstance(linha.manifest.get("requisitos"), dict)]
    if declaram:
        componentes = componentes_conhecidos(db)
        prontas = _prontas_no_andamento(db, machine_id)
        declaram.sort(key=lambda par: ((automacoes[par[0]]["key"], automacoes[par[0]]["version"]) in prontas, par[0]))
        orcamento = (catalog().message_byte_limit("agent.desired_state") - FOLGA_DO_ESTADO_DESEJADO
                     - _tamanho(automacoes) - _tamanho(runtimes))
        for indice, manifesto in declaram:
            requisitos = requisitos_para_o_agent(manifesto, componentes)
            if requisitos is None:
                continue
            custo = _tamanho({"requisitos": requisitos})
            if custo <= orcamento:
                automacoes[indice]["requisitos"] = requisitos
                orcamento -= custo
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
