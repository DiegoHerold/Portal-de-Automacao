"""Regras de detecção dos componentes e faixas de versão (Fase 3, 09/12/2026).

A semântica é a de ``contracts/desired-state/v1/README.md``, e os casos de ``deteccao-casos.json`` valem para o Portal
(aqui) e para o Agent (``agent/src/Biason.Agent.Core/Requisitos/``). Mudou uma regra: mude os casos.

- ``programa``: expressão regular, sem diferença de maiúsculas, em qualquer parte de ``inventario.programas[].nome``;
  a versão é a do programa.
- ``executavel``: nome igual (sem diferença de maiúsculas) em ``inventario.executaveis[].nome``; versão do executável.
- ``servico``: nome igual (sem diferença de maiúsculas) em ``inventario.servicos[].nome``; sem versão.
- ``odbc``: expressão regular, sem diferença de maiúsculas, em ``inventario.drivers_odbc[]``; sem versão.
- ``runtime``: chave igual em ``inventario.runtimes[].chave``; versão do runtime.

Um componente é achado se qualquer regra acha alguma coisa. Atende quando é achado e não há faixa, ou alguma versão
achada cabe na faixa. A versão mostrada é a maior achada (com faixa, a maior que cabe). Sem regras: não conferido
(``atende`` ``None``). Nada aqui roda na máquina: as regras são só texto comparado com o inventário.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cmp_to_key
from typing import Any

PROGRAMA = "programa"
EXECUTAVEL = "executavel"
SERVICO = "servico"
ODBC = "odbc"
RUNTIME = "runtime"
TIPOS_DE_REGRA = (PROGRAMA, EXECUTAVEL, SERVICO, ODBC, RUNTIME)
# Os tipos cujo padrão é expressão regular (os outros comparam o nome inteiro).
TIPOS_COM_EXPRESSAO = (PROGRAMA, ODBC)

_NUMEROS = re.compile(r"\s*([0-9]+(?:\.[0-9]+)*)")
_CLAUSULA = re.compile(r"^\s*(~=|==|!=|<=|>=|<|>)\s*(.+?)\s*$")


@dataclass(frozen=True)
class Deteccao:
    encontrado: bool
    versao: str | None
    atende: bool | None  # None: não conferido (componente sem regras)


# --------------------------------------------------------------------------- versões


def numeros_da_versao(texto: Any) -> tuple[int, ...] | None:
    """Os números do começo, separados por ponto: ``16.0.18129.20158`` → (16, 0, 18129, 20158); ``1.8.0_391`` →
    (1, 8, 0); ``2024 R1`` → (2024,). Sem número no começo, ``None`` (versão desconhecida)."""
    if not isinstance(texto, str):
        return None
    achado = _NUMEROS.match(texto)
    if achado is None:
        return None
    return tuple(int(parte) for parte in achado.group(1).split("."))


def _igualar(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """A mais curta ganha zeros no fim (``16`` é ``16.0.0.0``)."""
    tamanho = max(len(a), len(b))
    return a + (0,) * (tamanho - len(a)), b + (0,) * (tamanho - len(b))


def comparar_versoes(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    x, y = _igualar(a, b)
    return (x > y) - (x < y)


def _comeca_com(instalada: tuple[int, ...], prefixo: tuple[int, ...]) -> bool:
    x = instalada + (0,) * max(len(prefixo) - len(instalada), 0)
    return x[:len(prefixo)] == prefixo


def _clausula(instalada: tuple[int, ...], operador: str, texto: str) -> bool:
    curinga = texto.endswith(".*")
    alvo = numeros_da_versao(texto[:-2] if curinga else texto)
    if alvo is None:
        raise ValueError(f"versão inválida na faixa: {texto!r}")
    if curinga:
        if operador == "==":
            return _comeca_com(instalada, alvo)
        if operador == "!=":
            return not _comeca_com(instalada, alvo)
        raise ValueError(f"{operador} não aceita .*")
    if operador == "~=":
        # ~=2.1 é >=2.1, ==2.*; ~=2.1.3 é >=2.1.3, ==2.1.*.
        return comparar_versoes(instalada, alvo) >= 0 and (len(alvo) < 2 or _comeca_com(instalada, alvo[:-1]))
    comparacao = comparar_versoes(instalada, alvo)
    return {"==": comparacao == 0, "!=": comparacao != 0, ">=": comparacao >= 0, "<=": comparacao <= 0,
            ">": comparacao > 0, "<": comparacao < 0}[operador]


def cabe_na_faixa(versao: Any, faixa: str) -> bool:
    """A faixa é como no pip: cláusulas separadas por vírgula, todas precisam valer. Versão desconhecida (sem número
    no começo) ou faixa ilegível: não cabe."""
    instalada = numeros_da_versao(versao)
    if instalada is None or not isinstance(faixa, str):
        return False
    clausulas = [c for c in faixa.split(",") if c.strip()]
    if not clausulas:
        return False
    try:
        for clausula in clausulas:
            partes = _CLAUSULA.match(clausula)
            if partes is None or not _clausula(instalada, partes.group(1), partes.group(2)):
                return False
    except ValueError:
        return False
    return True


def faixa_legivel(faixa: Any) -> bool:
    """A faixa tem o formato que ``cabe_na_faixa`` entende (para a validação do cadastro e dos testes)."""
    if not isinstance(faixa, str) or not faixa.strip():
        return False
    try:
        for clausula in faixa.split(","):
            partes = _CLAUSULA.match(clausula)
            if partes is None:
                return False
            _clausula((0,), partes.group(1), partes.group(2))
    except ValueError:
        return False
    return True


def maior_versao(versoes: Iterable[str]) -> str | None:
    conhecidas = [(v, numeros_da_versao(v)) for v in versoes]
    conhecidas = [(v, n) for v, n in conhecidas if n is not None]
    if not conhecidas:
        return None
    return max(conhecidas, key=cmp_to_key(lambda a, b: comparar_versoes(a[1], b[1])))[0]


# --------------------------------------------------------------------------- regras sobre o inventário


def _lista(inventario: Mapping[str, Any], campo: str) -> list[Any]:
    valor = inventario.get(campo) if isinstance(inventario, Mapping) else None
    return valor if isinstance(valor, list) else []


def _expressao(padrao: str) -> re.Pattern[str] | None:
    try:
        return re.compile(padrao, re.IGNORECASE)
    except re.error:
        return None


def achados_da_regra(regra: Mapping[str, Any], inventario: Mapping[str, Any]) -> list[str | None]:
    """O que a regra acha no inventário: uma versão (ou ``None``, achado sem versão) por coisa achada."""
    tipo, padrao = regra.get("tipo"), regra.get("padrao")
    if not isinstance(padrao, str) or not padrao:
        return []
    achados: list[str | None] = []
    if tipo in TIPOS_COM_EXPRESSAO:
        expressao = _expressao(padrao)
        if expressao is None:
            return []
        if tipo == PROGRAMA:
            for programa in _lista(inventario, "programas"):
                nome = programa.get("nome") if isinstance(programa, Mapping) else None
                if isinstance(nome, str) and expressao.search(nome):
                    achados.append(programa.get("versao") if isinstance(programa.get("versao"), str) else None)
        else:
            achados.extend(None for driver in _lista(inventario, "drivers_odbc")
                           if isinstance(driver, str) and expressao.search(driver))
        return achados
    alvo = padrao.casefold()
    if tipo == EXECUTAVEL:
        for executavel in _lista(inventario, "executaveis"):
            nome = executavel.get("nome") if isinstance(executavel, Mapping) else None
            if isinstance(nome, str) and nome.casefold() == alvo:
                achados.append(executavel.get("versao") if isinstance(executavel.get("versao"), str) else None)
    elif tipo == SERVICO:
        achados.extend(None for servico in _lista(inventario, "servicos")
                       if isinstance(servico, Mapping) and isinstance(servico.get("nome"), str)
                       and servico["nome"].casefold() == alvo)
    elif tipo == RUNTIME:
        for runtime in _lista(inventario, "runtimes"):
            if isinstance(runtime, Mapping) and runtime.get("chave") == padrao:
                achados.append(runtime.get("versao") if isinstance(runtime.get("versao"), str) else None)
    return achados


def detectar(requisito: Mapping[str, Any], inventario: Mapping[str, Any] | None) -> Deteccao:
    """``requisito``: ``{chave, versao?, obrigatorio, regras}`` (como no estado desejado). ``inventario``: o bloco
    ``inventario`` do ``agent.profile.updated``."""
    regras = [r for r in requisito.get("regras") or [] if isinstance(r, Mapping)]
    if not regras:
        return Deteccao(False, None, None)
    achados: list[str | None] = []
    for regra in regras:
        achados.extend(achados_da_regra(regra, inventario or {}))
    if not achados:
        return Deteccao(False, None, False)
    versoes = [v for v in achados if v is not None and numeros_da_versao(v) is not None]
    faixa = requisito.get("versao")
    if not isinstance(faixa, str) or not faixa.strip():
        return Deteccao(True, maior_versao(versoes), True)
    cabem = [v for v in versoes if cabe_na_faixa(v, faixa)]
    if cabem:
        return Deteccao(True, maior_versao(cabem), True)
    return Deteccao(True, maior_versao(versoes), False)
