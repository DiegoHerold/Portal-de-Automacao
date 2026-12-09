"""Limpeza do catálogo (regras em ``governance/domain/configuracoes.py``)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session


def rascunhos_de_publicacao(db: Session, corte: datetime, lote: int) -> int:
    """Rascunhos de publicação mais antigos que o corte (e a pasta de cada um); os vencidos perdem a pasta já."""
    from modules.catalog.infrastructure.rascunhos import Rascunhos

    return Rascunhos(db).limpar(corte, lote)
