"""O que uma versão precisa da máquina (Fase 3, 09/12/2026), lido do ``automation.yaml`` guardado na versão.

- ``modo``: ``execution.mode`` (``tela``, ``navegador``, ``segundo_plano``; as formas antigas ``interactive``,
  ``browser``, ``background`` e ``interactive_session: true`` também valem). Sem modo e com entrada
  ``browser-playwright``: navegador.
- ``programas``: ``requisitos.programas`` (chave ou ``{id, versao?, obrigatorio?}``; sem ``obrigatorio``, é
  obrigatório), com o nome e as regras do catálogo de componentes. Componente fora do catálogo ou desativado: regras
  vazias (não conferido).
- ``acessos``: ``requisitos.acessos``.
- ``compatibility`` (opcional, fora do contrato 1.2): ``{sistemas|os|operating_systems, arquiteturas|architectures}``;
  ``resources.memory_mb`` só quando o manifesto declara.

O formato de saída é o de ``contracts/desired-state/v1/desired-state.schema.json#/$defs/requisitos``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

TELA = "tela"
NAVEGADOR = "navegador"
SEGUNDO_PLANO = "segundo_plano"
MODOS = {"tela": TELA, "interactive": TELA, "navegador": NAVEGADOR, "browser": NAVEGADOR,
         "segundo_plano": SEGUNDO_PLANO, "background": SEGUNDO_PLANO}

MAXIMO_DE_PROGRAMAS = 30
MAXIMO_DE_ACESSOS = 30
MAXIMO_DE_REGRAS = 10
CHAVE = re.compile(r"^[a-z][a-z0-9]*([._-][a-z0-9]+)*$")
ACESSO = re.compile(r"^(https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[^\s]*)?|[A-Za-z0-9.-]+:[0-9]{1,5})$")


@dataclass(frozen=True)
class ComponenteConhecido:
    """Um componente do catálogo (Catalog), como o Fleet precisa dele."""

    chave: str
    nome: str
    regras: tuple[dict[str, str], ...] = ()
    instalacao: str = "manual"  # portal | manual
    instrucoes: str | None = None
    ativo: bool = True


@dataclass(frozen=True)
class Exigencias:
    """Tudo o que a versão pede, já normalizado (o Portal usa na prévia; o Agent recebe ``requisitos``)."""

    modo: str | None
    programas: tuple[dict[str, Any], ...] = ()
    acessos: tuple[str, ...] = ()
    sistemas: tuple[str, ...] = ()
    arquiteturas: tuple[str, ...] = ()
    memoria_mb: int | None = None
    python: str | None = None
    python_publicado: bool = False
    componentes: Mapping[str, ComponenteConhecido] = field(default_factory=dict)


def _bloco(manifesto: Mapping[str, Any] | None, nome: str) -> Mapping[str, Any]:
    valor = (manifesto or {}).get(nome)
    return valor if isinstance(valor, Mapping) else {}


def modo_do_manifesto(manifesto: Mapping[str, Any] | None) -> str | None:
    execucao = _bloco(manifesto, "execution")
    modo = execucao.get("mode")
    if isinstance(modo, str) and modo in MODOS:
        return MODOS[modo]
    if execucao.get("interactive_session") is True:
        return TELA
    if _bloco(manifesto, "entrypoint").get("type") == "browser-playwright":
        return NAVEGADOR
    return None


def programas_do_manifesto(manifesto: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """``[{chave, versao?, obrigatorio}]`` sem repetir chave, só as que cabem no contrato."""
    saida: list[dict[str, Any]] = []
    vistas: set[str] = set()
    declarados = _bloco(manifesto, "requisitos").get("programas")
    for item in declarados if isinstance(declarados, list) else []:
        if isinstance(item, str):
            chave, versao, obrigatorio = item, None, True
        elif isinstance(item, Mapping):
            chave, versao, obrigatorio = item.get("id"), item.get("versao"), item.get("obrigatorio", True)
        else:
            continue
        if not isinstance(chave, str) or len(chave) > 120 or not CHAVE.fullmatch(chave) or chave in vistas:
            continue
        vistas.add(chave)
        programa: dict[str, Any] = {"chave": chave}
        if isinstance(versao, str) and versao.strip() and len(versao) <= 60:
            programa["versao"] = versao
        programa["obrigatorio"] = obrigatorio if isinstance(obrigatorio, bool) else True
        saida.append(programa)
        if len(saida) == MAXIMO_DE_PROGRAMAS:
            break
    return saida


def acessos_do_manifesto(manifesto: Mapping[str, Any] | None) -> list[str]:
    acessos = _bloco(manifesto, "requisitos").get("acessos")
    saida: list[str] = []
    for acesso in acessos if isinstance(acessos, list) else []:
        if isinstance(acesso, str) and len(acesso) <= 300 and ACESSO.fullmatch(acesso) and acesso not in saida:
            saida.append(acesso)
    return saida[:MAXIMO_DE_ACESSOS]


def _lista_de_textos(valor: Any) -> tuple[str, ...]:
    if isinstance(valor, str):
        valor = [valor]
    if not isinstance(valor, list):
        return ()
    return tuple(v.strip().lower() for v in valor if isinstance(v, str) and v.strip())


def compatibilidade_do_manifesto(manifesto: Mapping[str, Any] | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(sistemas, arquiteturas) do bloco ``compatibility`` (vazio: qualquer um)."""
    bloco = _bloco(manifesto, "compatibility")
    sistemas = _lista_de_textos(bloco.get("sistemas", bloco.get("os", bloco.get("operating_systems"))))
    arquiteturas = _lista_de_textos(bloco.get("arquiteturas", bloco.get("architectures")))
    return sistemas, arquiteturas


def memoria_do_manifesto(manifesto: Mapping[str, Any] | None) -> int | None:
    memoria = _bloco(manifesto, "resources").get("memory_mb")
    return memoria if isinstance(memoria, int) and not isinstance(memoria, bool) and memoria > 0 else None


def com_regras(programas: list[dict[str, Any]], componentes: Mapping[str, ComponenteConhecido]) -> list[dict[str, Any]]:
    """Os programas com o nome e as regras do catálogo (fora dele ou desativado: regras vazias, não conferido)."""
    saida = []
    for programa in programas:
        componente = componentes.get(programa["chave"])
        item = {"chave": programa["chave"]}
        if componente is not None and componente.nome:
            item["nome"] = componente.nome[:120]
        if "versao" in programa:
            item["versao"] = programa["versao"]
        item["obrigatorio"] = programa["obrigatorio"]
        regras = list(componente.regras)[:MAXIMO_DE_REGRAS] if componente is not None and componente.ativo else []
        item["regras"] = [{"tipo": r["tipo"], "padrao": r["padrao"]} for r in regras]
        saida.append(item)
    return saida


def requisitos_para_o_agent(manifesto: Mapping[str, Any] | None,
                            componentes: Mapping[str, ComponenteConhecido]) -> dict[str, Any] | None:
    """O bloco ``requisitos`` do estado desejado, só para a versão que declara programas ou acessos."""
    programas = programas_do_manifesto(manifesto)
    acessos = acessos_do_manifesto(manifesto)
    if not programas and not acessos:
        return None
    requisitos: dict[str, Any] = {}
    modo = modo_do_manifesto(manifesto)
    if modo is not None:
        requisitos["modo"] = modo
    requisitos["programas"] = com_regras(programas, componentes)
    requisitos["acessos"] = acessos
    return requisitos


def exigencias_da_versao(manifesto: Mapping[str, Any] | None, componentes: Mapping[str, ComponenteConhecido], *,
                         python: str | None, python_publicado: bool) -> Exigencias:
    sistemas, arquiteturas = compatibilidade_do_manifesto(manifesto)
    return Exigencias(modo=modo_do_manifesto(manifesto),
                      programas=tuple(com_regras(programas_do_manifesto(manifesto), componentes)),
                      acessos=tuple(acessos_do_manifesto(manifesto)), sistemas=sistemas, arquiteturas=arquiteturas,
                      memoria_mb=memoria_do_manifesto(manifesto), python=python, python_publicado=python_publicado,
                      componentes=dict(componentes))
