"""Leitura dos parâmetros que a pessoa informou ao pedir a execução (``execution.input["parametros"]``)."""

from __future__ import annotations

from typing import Any


def competencia(entrada: Any) -> str | None:
    """A competência pedida, quando a automação tem um campo com esse nome (``competencia``,
    ``competencia_inicial``...). Nada é inventado: sem o campo, ``None``."""
    parametros = (entrada or {}).get("parametros") if isinstance(entrada, dict) else None
    if not isinstance(parametros, dict):
        return None
    if parametros.get("competencia") not in (None, ""):
        return str(parametros["competencia"])
    for chave, valor in parametros.items():
        if "competencia" in str(chave).lower() and valor not in (None, "") and not isinstance(valor, (dict, list)):
            return str(valor)
    return None
