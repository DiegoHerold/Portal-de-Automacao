"""Implantação de uma versão numa máquina (Fase 4, 10/12/2026).

O Agent manda ``agent.implantacao.relatorio`` a cada mudança de etapa e no fim (só para o Portal que manda o recurso
``implantacao`` no estado desejado); vale o último de cada máquina, chave e versão. As dez etapas, na ordem: diagnostico,
download, integridade, ambiente, pre_instalacao, dependencias, configuracao, testes, registro, disponivel. Um
relatório atrasado (revisão menor, ou a mesma com ``atualizada_em`` mais velho) não apaga o guardado.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from modules.fleet.domain.distribuicao import ETAPAS

SITUACOES = ("em_andamento", "disponivel", "reprovada", "aguardando_configuracao", "nao_atende", "falhou")
# Etapa parada nela: em andamento, esperando algo ou que falhou.
_PARADA_NELA = ("em_andamento", "aguardando", "falhou")


def etapa_atual(etapas: Iterable[Mapping[str, Any]]) -> str | None:
    """A etapa em que a implantação está: a primeira (na ordem das dez) em andamento, aguardando ou que falhou; sem
    nenhuma assim, a mais adiantada que já saiu de pendente. ``None`` se todas estão pendentes."""
    por_etapa = {str(e.get("etapa")): str(e.get("situacao")) for e in etapas if isinstance(e, Mapping)}
    for etapa in ETAPAS:
        if por_etapa.get(etapa) in _PARADA_NELA:
            return etapa
    andou = [etapa for etapa in ETAPAS if por_etapa.get(etapa) not in (None, "pendente")]
    return andou[-1] if andou else None
