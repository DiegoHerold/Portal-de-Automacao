"""Catálogo de componentes (Fase 3, 09/12/2026): os programas, runtimes, navegadores, drivers e serviços que as
automações pedem em ``requisitos.programas``, com as regras de detecção (``contracts/desired-state/v1/README.md``).

O Agent só instala sozinho o que é portátil e assinado pelo Portal (``instalacao: portal``, hoje o Python de
Runtimes); o resto ele só detecta, e a máquina fica "requer intervenção" com as instruções daqui.

As expressões regulares (regras ``programa`` e ``odbc``) ficam no pedaço comum entre Python e .NET: o cadastro recusa
``(?`` (grupos especiais e lookaround), referências ``\\1``..``\\9`` e ``\\k``, e mais de 200 caracteres.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

TIPOS = ("programa", "runtime", "navegador", "driver", "servico")
INSTALACOES = ("portal", "manual")
TIPOS_DE_REGRA = ("programa", "executavel", "servico", "odbc", "runtime")
REGRAS_COM_EXPRESSAO = ("programa", "odbc")
SISTEMAS = ("windows",)
ARQUITETURAS = ("x64", "x86", "arm64")
MAXIMO_DE_REGRAS = 10
MAXIMO_DO_PADRAO = 200
CHAVE = re.compile(r"^[a-z][a-z0-9]*([._-][a-z0-9]+)*$")

# Os textos livres: (campo, tamanho máximo).
TEXTOS = (("descricao", 2000), ("instrucoes", 4000), ("origem_oficial", 300), ("licenca", 120),
          ("politica_de_atualizacao", 300))
CAMPOS = ("chave", "nome", "tipo", "descricao", "regras", "instalacao", "runtime_chave", "instrucoes", "origem_oficial",
          "licenca", "precisa_admin", "precisa_reiniciar", "politica_de_atualizacao", "sistemas", "arquiteturas", "ativo")
PADRAO = {"descricao": None, "regras": [], "runtime_chave": None, "instrucoes": None, "origem_oficial": None,
          "licenca": None, "precisa_admin": False, "precisa_reiniciar": False, "politica_de_atualizacao": None,
          "sistemas": ["windows"], "arquiteturas": ["x64"], "ativo": True}


class ComponenteInvalido(ValueError):
    pass


def conferir_expressao(padrao: str) -> None:
    """Recusa o que sai do pedaço comum entre Python e .NET e o que não compila no Python."""
    dentro_da_classe = False
    i = 0
    while i < len(padrao):
        caractere = padrao[i]
        if caractere == "\\":
            seguinte = padrao[i + 1] if i + 1 < len(padrao) else ""
            if seguinte and seguinte in "123456789":
                raise ComponenteInvalido(f"A expressão não pode ter referência a grupo (\\{seguinte}).")
            if seguinte == "k":
                raise ComponenteInvalido("A expressão não pode ter referência a grupo por nome (\\k).")
            i += 2
            continue
        if dentro_da_classe:
            if caractere == "]":
                dentro_da_classe = False
        elif caractere == "[":
            dentro_da_classe = True
            # ``[]...]`` e ``[^]...]``: o primeiro ``]`` é literal.
            if padrao[i + 1:i + 2] == "^":
                i += 1
            if padrao[i + 1:i + 2] == "]":
                i += 1
        elif caractere == "(" and padrao[i + 1:i + 2] == "?":
            raise ComponenteInvalido("A expressão não pode ter (? (grupos especiais, lookahead ou lookbehind).")
        i += 1
    try:
        re.compile(padrao)
    except re.error as exc:
        raise ComponenteInvalido(f"A expressão não é válida: {exc}.") from exc


def validar_regra(regra: Any) -> dict[str, str]:
    if not isinstance(regra, Mapping) or set(regra) - {"tipo", "padrao"}:
        raise ComponenteInvalido("Cada regra tem só tipo e padrao.")
    tipo, padrao = regra.get("tipo"), regra.get("padrao")
    if tipo not in TIPOS_DE_REGRA:
        raise ComponenteInvalido(f"Tipo de regra inválido: use {', '.join(TIPOS_DE_REGRA)}.")
    if not isinstance(padrao, str) or not padrao.strip():
        raise ComponenteInvalido("Informe o padrão da regra.")
    if len(padrao) > MAXIMO_DO_PADRAO:
        raise ComponenteInvalido(f"O padrão da regra tem mais de {MAXIMO_DO_PADRAO} caracteres.")
    if tipo in REGRAS_COM_EXPRESSAO:
        conferir_expressao(padrao)
    return {"tipo": tipo, "padrao": padrao}


def _texto(valor: Any, campo: str, maximo: int) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ComponenteInvalido(f"{campo}: informe um texto.")
    valor = valor.strip()
    if len(valor) > maximo:
        raise ComponenteInvalido(f"{campo}: até {maximo} caracteres.")
    return valor or None


def _lista(valor: Any, campo: str, aceitos: tuple[str, ...]) -> list[str]:
    if not isinstance(valor, list) or not valor or any(v not in aceitos for v in valor):
        raise ComponenteInvalido(f"{campo}: escolha entre {', '.join(aceitos)}.")
    return sorted(set(valor), key=aceitos.index)


def _booleano(valor: Any, campo: str) -> bool:
    if not isinstance(valor, bool):
        raise ComponenteInvalido(f"{campo}: true ou false.")
    return valor


def validar_chave(chave: Any) -> str:
    if not isinstance(chave, str) or not 1 <= len(chave) <= 120 or not CHAVE.fullmatch(chave):
        raise ComponenteInvalido("chave: minúsculas, números e . _ - entre eles (ex.: dominio, vcredist-x64), até 120.")
    return chave


def validar_componente(corpo: Any, *, atual: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """O componente inteiro, conferido. ``atual``: o que já está gravado (no PUT, o que não vier fica como está;
    a chave não muda)."""
    if not isinstance(corpo, Mapping):
        raise ComponenteInvalido("Mande o componente como objeto.")
    desconhecidos = set(corpo) - set(CAMPOS) - {"criado_em", "atualizado_em", "usado_por"}
    if desconhecidos:
        raise ComponenteInvalido(f"Campo desconhecido: {', '.join(sorted(desconhecidos))}.")
    base = dict(PADRAO) if atual is None else {k: atual[k] for k in CAMPOS if k in atual}
    dados = {**base, **{k: corpo[k] for k in CAMPOS if k in corpo}}
    if atual is not None and "chave" in corpo and corpo["chave"] != atual["chave"]:
        raise ComponenteInvalido("A chave do componente não muda.")
    saida: dict[str, Any] = {"chave": validar_chave(dados.get("chave"))}
    nome = dados.get("nome")
    if not isinstance(nome, str) or not 1 <= len(nome.strip()) <= 120:
        raise ComponenteInvalido("nome: de 1 a 120 caracteres.")
    saida["nome"] = nome.strip()
    if dados.get("tipo") not in TIPOS:
        raise ComponenteInvalido(f"tipo: use {', '.join(TIPOS)}.")
    saida["tipo"] = dados["tipo"]
    regras = dados.get("regras")
    if not isinstance(regras, list) or len(regras) > MAXIMO_DE_REGRAS:
        raise ComponenteInvalido(f"regras: uma lista de até {MAXIMO_DE_REGRAS}.")
    saida["regras"] = [validar_regra(r) for r in regras]
    if dados.get("instalacao") not in INSTALACOES:
        raise ComponenteInvalido("instalacao: portal (o Portal Biason instala) ou manual.")
    saida["instalacao"] = dados["instalacao"]
    runtime_chave = dados.get("runtime_chave")
    if saida["instalacao"] == "portal":
        if not isinstance(runtime_chave, str) or not CHAVE.fullmatch(runtime_chave) or len(runtime_chave) > 120:
            raise ComponenteInvalido("runtime_chave: com instalação pelo Portal, informe o runtime (ex.: python).")
        saida["runtime_chave"] = runtime_chave
    else:
        if runtime_chave is not None:
            raise ComponenteInvalido("runtime_chave: só vale com instalação pelo Portal.")
        saida["runtime_chave"] = None
    for campo, maximo in TEXTOS:
        saida[campo] = _texto(dados.get(campo), campo, maximo)
    saida["precisa_admin"] = _booleano(dados.get("precisa_admin"), "precisa_admin")
    saida["precisa_reiniciar"] = _booleano(dados.get("precisa_reiniciar"), "precisa_reiniciar")
    saida["sistemas"] = _lista(dados.get("sistemas"), "sistemas", SISTEMAS)
    saida["arquiteturas"] = _lista(dados.get("arquiteturas"), "arquiteturas", ARQUITETURAS)
    saida["ativo"] = _booleano(dados.get("ativo"), "ativo")
    return saida


def chaves_pedidas(manifesto: Mapping[str, Any] | None) -> set[str]:
    """As chaves de componente em ``requisitos.programas`` de um ``automation.yaml`` (chave ou ``{id}``)."""
    requisitos = (manifesto or {}).get("requisitos")
    programas = requisitos.get("programas") if isinstance(requisitos, Mapping) else None
    chaves: set[str] = set()
    for item in programas if isinstance(programas, list) else []:
        chave = item if isinstance(item, str) else item.get("id") if isinstance(item, Mapping) else None
        if isinstance(chave, str):
            chaves.add(chave)
    return chaves
