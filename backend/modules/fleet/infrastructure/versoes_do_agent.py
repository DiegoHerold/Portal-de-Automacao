"""Montagem das versões do Portal Biason e do estado desejado com as peças reais (Fase 4)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from modules.fleet.application.use_cases.versoes_do_agent import EstadoDesejadoDasMaquinas, VersoesDoAgent
from modules.fleet.infrastructure.repositories.sqlalchemy_versoes_do_agent import SqlAlchemyVersoesDoAgent


def montar_versoes(db: Session) -> VersoesDoAgent:
    from modules.catalog.infrastructure.publicacao import montar_publicacao
    from modules.governance.infrastructure.adapters import build_governance_adapters

    return VersoesDoAgent(Path(get_settings().pasta_das_versoes_do_agent), SqlAlchemyVersoesDoAgent(db),
                          declaracao=montar_publicacao(db).declaracao_e_sequencia,
                          auditoria=build_governance_adapters(db).audit)


def montar_estado_desejado(db: Session) -> EstadoDesejadoDasMaquinas:
    from modules.fleet.infrastructure.adapters import build_fleet_adapters
    from modules.fleet.infrastructure.preparos import itens_desejados

    versoes = montar_versoes(db)
    return EstadoDesejadoDasMaquinas(versoes.repo, versoes, build_fleet_adapters(db).commands,
                                     auto_teste=lambda machine_id, versao: pedir_eco(db, machine_id, versao),
                                     conteudo=lambda machine_id: itens_desejados(db, machine_id))


CHAVE_DO_ECO = "biason.eco"


def pedir_eco(db: Session, machine_id: str, versao: str) -> str | None:
    """O eco (``agent/eco``) preso à máquina que entrou em observação, se ele está publicado, assinado e a máquina o roda
    (o mesmo pedido do Executar, origem ``auto_teste``). Devolve a execução, ou ``None`` (sem eco publicado, por
    exemplo: aí a observação segue só pela conexão e pelo tempo)."""
    import logging

    from fastapi import HTTPException
    from sqlalchemy import select

    from modules.catalog.api.itens import pedir_execucao_da_automacao
    from modules.catalog.infrastructure.orm.models import (
        CatalogAutomationRecord,
        CatalogAutomationVersionRecord,
        PublicacaoRecord,
    )
    from modules.telemetry.api.janela import roda_na_maquina

    # O eco é a automação publicada (assinada) com a chave biason.eco, a do agent/eco/automation.yaml.
    eco = db.scalar(select(CatalogAutomationVersionRecord.automation_id)
                    .join(PublicacaoRecord, PublicacaoRecord.automation_version_id == CatalogAutomationVersionRecord.id)
                    .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
                    .where(PublicacaoRecord.chave == CHAVE_DO_ECO, CatalogAutomationRecord.is_active.is_(True))
                    .order_by(CatalogAutomationVersionRecord.id.desc()).limit(1))
    if eco is None or not roda_na_maquina(db, machine_id, eco):
        return None
    try:
        pedido = pedir_execucao_da_automacao(db, eco, {"chaves": [], "parametros": {}, "maquina_id": machine_id},
                                             solicitante="sistema", origem="auto_teste")
    except HTTPException as exc:
        logging.getLogger(__name__).warning("eco do auto-teste não pedido na máquina %s (versão %s): %s", machine_id, versao, exc.detail)
        return None
    return pedido.get("execution_id") or next((j["job_id"] for j in pedido.get("jobs") or []), None)


def avisar(agent_ids: set[str]) -> None:
    """Depois do commit: o gateway entrega na hora os comandos novos."""
    from modules.telemetry.infrastructure.realtime.postgres import CANAL_AGENT, notificar

    for agent_id in agent_ids:
        notificar(CANAL_AGENT, agent_id)
