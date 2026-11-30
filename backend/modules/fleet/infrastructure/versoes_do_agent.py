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

    versoes = montar_versoes(db)
    return EstadoDesejadoDasMaquinas(versoes.repo, versoes, build_fleet_adapters(db).commands)


def avisar(agent_ids: set[str]) -> None:
    """Depois do commit: o gateway entrega na hora os comandos novos."""
    from modules.telemetry.infrastructure.realtime.postgres import CANAL_AGENT, notificar

    for agent_id in agent_ids:
        notificar(CANAL_AGENT, agent_id)
