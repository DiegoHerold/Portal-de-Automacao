"""A versão em configuração de uma automação (15/12/2026).

É a mais nova que ainda pode ir às máquinas: publicada ou aguardando assinatura (``ready``). As telas de configuração
(Requisitos, Configuração, Dados) e o assistente de Publicar automação mostram e gravam o que a automação precisa por
ela. Desde o ADR-073 a versão entra no catálogo no fim da Análise e só vira ``published`` ao ser assinada; olhar só as
publicadas deixava o assistente sem versão ("nenhuma versão publicada aparece") ou com a anterior.

A execução, a entrega de segredos e o estado desejado continuam pela versão exata de cada máquina (``versao(id)``).
Uma versão bloqueada ou depreciada sai da conta: a configuração volta para a anterior.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select, func, select

from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as Versao

SITUACOES = ("published", "ready")


def consultar(*colunas: Any, automation_id: int, limite: int = 1) -> Select[Any]:
    """As versões em configuração da automação, da mais nova para a mais antiga (a publicada por último, ou a que
    entrou no catálogo por último esperando assinatura)."""
    return (select(*colunas)
            .where(Versao.automation_id == automation_id, Versao.status.in_(SITUACOES))
            .order_by(func.coalesce(Versao.published_at, Versao.created_at).desc(), Versao.id.desc())
            .limit(limite))
