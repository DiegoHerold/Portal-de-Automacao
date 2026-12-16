"""O que o cartão do Catálogo mostra além da automação (16/12/2026): de onde ela vem, o repositório e o ramo, a
versão mais nova (a publicada ou, sem ela, a que espera assinatura) e se a última verificação achou atualização.
Uma consulta para todas, sem perguntar nada ao GitHub: "atualização disponível" é o que "Verificar atualização"
(aba Técnico) gravou na origem.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.catalog.infrastructure.orm.models import CatalogAutomationSourceRecord, CatalogAutomationVersionRecord


def resumo(db: Session, ids: Iterable[int]) -> list[dict[str, Any]]:
    ids = sorted(set(ids))
    if not ids:
        return []
    origens: dict[int, CatalogAutomationSourceRecord] = {}
    for origem in db.scalars(select(CatalogAutomationSourceRecord)
                             .where(CatalogAutomationSourceRecord.automation_id.in_(ids),
                                    CatalogAutomationSourceRecord.is_active.is_(True))
                             .order_by(CatalogAutomationSourceRecord.created_at.desc(),
                                       CatalogAutomationSourceRecord.id.desc())):
        origens.setdefault(origem.automation_id, origem)  # a mais nova de cada automação
    # A publicada mais nova; sem nenhuma publicada, a mais nova que espera assinatura ("ready").
    versoes: dict[int, CatalogAutomationVersionRecord] = {}
    esperando: dict[int, CatalogAutomationVersionRecord] = {}
    for versao in db.scalars(select(CatalogAutomationVersionRecord)
                             .where(CatalogAutomationVersionRecord.automation_id.in_(ids),
                                    CatalogAutomationVersionRecord.status.in_(("published", "ready")))
                             .order_by(CatalogAutomationVersionRecord.published_at.desc().nulls_last(),
                                       CatalogAutomationVersionRecord.created_at.desc(),
                                       CatalogAutomationVersionRecord.id.desc())):
        (versoes if versao.status == "published" else esperando).setdefault(versao.automation_id, versao)
    linhas = []
    for automation_id in ids:
        origem = origens.get(automation_id)
        versao = versoes.get(automation_id) or esperando.get(automation_id)
        repositorio = f"{origem.owner}/{origem.repository}" if origem and origem.owner and origem.repository else None
        linhas.append({
            "automation_id": automation_id,
            "origem": origem.type if origem else None,
            "repositorio": repositorio,
            "referencia": origem.branch if origem else None,
            "versao": versao.version if versao else None,
            "versao_publicada": bool(versao and versao.status == "published"),
            "publicada_em": (versao.published_at or versao.created_at) if versao else None,
            "atualizacao_disponivel": bool(origem and origem.sync_status == "update_available"),
            "verificada_em": origem.last_synced_at if origem else None,
        })
    return linhas
