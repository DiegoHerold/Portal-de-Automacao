"""Entrada do job (parâmetros e itens), a mesma nos dois modos (ADR-018). Funções puras.

O modo direto recebe a entrada em ``GET /direto/jobs/proximo``; o modo agente, em
``GET /api/v1/agent-gateway/attempts/{id}/input`` depois do commit. As duas saem de
``entrada_do_job``; a rota do Agent só passa a saída para o formato fechado do contrato
(``contracts/enrollment/v1/attempt-input.schema.json``) com ``entrada_para_o_agent``.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def entrada_do_job(parametros: dict[str, Any] | None, entrada: dict[str, Any] | None,
                   registrados: Iterable[tuple[str, str | None]] | None = None) -> dict[str, Any]:
    """Parâmetros e itens como a automação recebe.

    ``entrada`` é o ``input`` do job (retrato do pedido: ``dados_dos_itens``, ou ``itens`` antigos).
    ``registrados`` são os itens gravados do job, ``(chave, rótulo)`` em ordem de chave: cada um leva
    grupo, configuração, atributos e retomada do retrato. Sem itens gravados, vale o retrato como veio.
    """
    entrada = entrada or {}
    da_entrada = {str(i.get("chave")): i for i in (entrada.get("dados_dos_itens") or entrada.get("itens") or [])
                  if isinstance(i, dict)}

    def item(chave: str, rotulo: str | None) -> dict[str, Any]:
        dado = da_entrada.get(chave) or {}
        saida = {"chave": chave, "rotulo": rotulo, "grupo": dado.get("grupo"), "configuracao": dado.get("configuracao") or {},
                 "atributos": dado.get("atributos") or {}}
        if dado.get("retomada"):
            saida["retomada"] = dado["retomada"]  # execução continuada: o que já tinha sido feito
        return saida

    return {
        "parametros": dict(parametros or {}),
        "itens": [item(chave, rotulo) for chave, rotulo in (registrados or [])] or list(da_entrada.values()),
    }


def entrada_para_o_agent(entrada: dict[str, Any]) -> dict[str, Any]:
    """A saída de ``entrada_do_job`` no formato fechado do contrato do Agent: todo item com chave,
    rótulo, grupo, configuração e atributos (objeto vazio no lugar de nulo), e a retomada só quando
    veio. O modo direto não passa por aqui (recebe ``entrada_do_job`` como sempre recebeu)."""
    itens = []
    for dado in entrada["itens"]:
        grupo = dado.get("grupo")
        rotulo = dado.get("rotulo")
        item: dict[str, Any] = {
            "chave": str(dado.get("chave")),
            "rotulo": None if rotulo is None else str(rotulo),
            "grupo": None if grupo is None else str(grupo),
            "configuracao": dado["configuracao"] if isinstance(dado.get("configuracao"), dict) else {},
            "atributos": dado["atributos"] if isinstance(dado.get("atributos"), dict) else {},
        }
        if isinstance(dado.get("retomada"), dict):
            item["retomada"] = dado["retomada"]
        itens.append(item)
    return {"parametros": dict(entrada["parametros"]), "itens": itens}


def quantos_itens(entrada: dict[str, Any] | None) -> int:
    """Tamanho da entrada para a oferta (``input_summary.itens``): os itens do retrato do pedido."""
    entrada = entrada or {}
    retrato = entrada_do_job({}, entrada)["itens"]
    if retrato:
        return len(retrato)
    chaves = entrada.get("itens")
    return len(chaves) if isinstance(chaves, list) else 0
