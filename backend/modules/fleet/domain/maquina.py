"""Campos da máquina que o administrador escolhe (ADR-019 e seção 7 do plano do Agent).

- ``tipo``: ``dedicada`` (o robô entra sozinho) ou ``pc_funcionario`` (PC de uma pessoa).
- ``horario_da_pessoa``: só no PC de funcionário, ``{dias: [1..7], inicio: "HH:MM", fim: "HH:MM"}``
  (1 = segunda). Fora desse horário o robô pode usar a tela. Nulo: sem horário definido.
- ``simultaneas_segundo_plano``: quantas automações em segundo plano rodam juntas (padrão 2).
  Automação de tela é sempre uma por vez.
- ``grupo`` (Fase 3): texto livre até 80 para achar e filtrar na distribuição; nulo ou vazio, sem grupo.
- ``ambiente`` (Fase 3): ``producao`` (padrão) ou ``homologacao``.
"""

from __future__ import annotations

import re
from typing import Any

DEDICADA = "dedicada"
PC_FUNCIONARIO = "pc_funcionario"
TIPOS = (DEDICADA, PC_FUNCIONARIO)
SIMULTANEAS_PADRAO = 2
SIMULTANEAS_MAXIMO = 20
HORARIO_SUGERIDO = {"dias": [1, 2, 3, 4, 5], "inicio": "07:00", "fim": "19:00"}

_HORA = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
CAMPOS = ("tipo", "horario_da_pessoa", "simultaneas_segundo_plano", "grupo", "ambiente")
AMBIENTES = ("producao", "homologacao")
GRUPO_MAXIMO = 80


class CampoDaMaquinaInvalido(ValueError):
    pass


def validar_tipo(valor: Any) -> str:
    if valor not in TIPOS:
        raise CampoDaMaquinaInvalido("tipo: use 'dedicada' ou 'pc_funcionario'.")
    return valor


def validar_horario(valor: Any) -> dict[str, Any] | None:
    if valor is None:
        return None
    if not isinstance(valor, dict) or set(valor) != {"dias", "inicio", "fim"}:
        raise CampoDaMaquinaInvalido("horario_da_pessoa: informe dias, inicio e fim.")
    dias = valor["dias"]
    if (not isinstance(dias, list) or not dias or len(set(dias)) != len(dias)
            or any(isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= 7 for d in dias)):
        raise CampoDaMaquinaInvalido("horario_da_pessoa.dias: de 1 (segunda) a 7 (domingo), sem repetir.")
    inicio, fim = valor["inicio"], valor["fim"]
    if not isinstance(inicio, str) or not isinstance(fim, str) or not _HORA.fullmatch(inicio) or not _HORA.fullmatch(fim):
        raise CampoDaMaquinaInvalido("horario_da_pessoa: inicio e fim no formato HH:MM.")
    if inicio == fim:
        raise CampoDaMaquinaInvalido("horario_da_pessoa: inicio e fim não podem ser iguais.")
    return {"dias": sorted(dias), "inicio": inicio, "fim": fim}


def validar_simultaneas(valor: Any) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or not 1 <= valor <= SIMULTANEAS_MAXIMO:
        raise CampoDaMaquinaInvalido(f"simultaneas_segundo_plano: de 1 a {SIMULTANEAS_MAXIMO}.")
    return valor


def validar_grupo(valor: Any) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str) or len(valor.strip()) > GRUPO_MAXIMO:
        raise CampoDaMaquinaInvalido(f"grupo: um texto de até {GRUPO_MAXIMO} caracteres, ou nulo.")
    return valor.strip() or None


def validar_ambiente(valor: Any) -> str:
    if valor not in AMBIENTES:
        raise CampoDaMaquinaInvalido("ambiente: use 'producao' ou 'homologacao'.")
    return valor


def campos_da_maquina(corpo: dict[str, Any], *, tipo_atual: str | None = None) -> dict[str, Any]:
    """Só os campos informados, já conferidos. Máquina dedicada não tem horário da pessoa:
    virar dedicada apaga o horário; mandar horário para uma dedicada é erro."""
    saida: dict[str, Any] = {}
    if "tipo" in corpo:
        saida["tipo"] = validar_tipo(corpo["tipo"])
    if "horario_da_pessoa" in corpo:
        saida["horario_da_pessoa"] = validar_horario(corpo["horario_da_pessoa"])
    if "simultaneas_segundo_plano" in corpo:
        saida["simultaneas_segundo_plano"] = validar_simultaneas(corpo["simultaneas_segundo_plano"])
    if "grupo" in corpo:
        saida["grupo"] = validar_grupo(corpo["grupo"])
    if "ambiente" in corpo:
        saida["ambiente"] = validar_ambiente(corpo["ambiente"])
    tipo_final = saida.get("tipo", tipo_atual)
    if tipo_final == DEDICADA:
        if saida.get("horario_da_pessoa") is not None:
            raise CampoDaMaquinaInvalido("horario_da_pessoa: só vale para PC de funcionário.")
        if "tipo" in saida:
            saida["horario_da_pessoa"] = None
    return saida


def simultaneas_de(capacidade: dict[str, Any] | None) -> int:
    valor = (capacidade or {}).get("background")
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else SIMULTANEAS_PADRAO
