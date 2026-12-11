"""O catálogo único dos códigos de erro (``contracts/errors/v1/catalogo.json``, Agent 0.5.0).

O Agent e o Portal mandam o código fixo e o detalhe de cada ocorrência; a tela mostra, junto, o que aconteceu, o que
fazer e quem resolve, sempre deste arquivo (nunca uma cópia no frontend). Código que não está no catálogo, mas é uma
recusa de oferta (``contracts/errors/rejection-codes.json``), sai só com o título de lá.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from modules.shared.infrastructure.contracts import CONTRACTS_ROOT

CATALOGO = CONTRACTS_ROOT / "errors" / "v1" / "catalogo.json"
RECUSAS_DE_OFERTA = CONTRACTS_ROOT / "errors" / "rejection-codes.json"


@lru_cache(maxsize=1)
def catalogo() -> dict[str, dict[str, Any]]:
    return json.loads(CATALOGO.read_text(encoding="utf-8"))["codigos"]


@lru_cache(maxsize=1)
def _recusas() -> dict[str, str]:
    return json.loads(RECUSAS_DE_OFERTA.read_text(encoding="utf-8")).get("x-descricao", {})


def explicar(codigo: str | None) -> dict[str, Any] | None:
    """``{codigo, titulo, o_que_fazer, quem_resolve, tenta_de_novo}``; ``None`` para código desconhecido ou vazio."""
    if not codigo:
        return None
    item = catalogo().get(codigo)
    if item is not None:
        return {"codigo": codigo, "titulo": item["titulo"], "o_que_fazer": item["o_que_fazer"],
                "quem_resolve": item["quem_resolve"], "tenta_de_novo": item["tenta_de_novo"]}
    titulo = _recusas().get(codigo)
    if titulo is not None:
        return {"codigo": codigo, "titulo": titulo, "o_que_fazer": None, "quem_resolve": None, "tenta_de_novo": None}
    return None
