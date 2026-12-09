"""Catálogo de componentes (Fase 3): validação do cadastro, sem banco."""

from __future__ import annotations

import pytest

from modules.catalog.domain.componentes import (
    ComponenteInvalido,
    chaves_pedidas,
    conferir_expressao,
    validar_componente,
)

BASE = {"chave": "dominio", "nome": "Domínio Contábil", "tipo": "programa", "instalacao": "manual",
        "regras": [{"tipo": "programa", "padrao": "^Dom[ií]nio"}]}


def test_componente_valido_com_padroes() -> None:
    componente = validar_componente(BASE)
    assert componente["chave"] == "dominio" and componente["ativo"] is True
    assert componente["sistemas"] == ["windows"] and componente["runtime_chave"] is None


@pytest.mark.parametrize("padrao, trecho", [
    ("(a)\\1", "referência a grupo"),
    ("a\\k<x>", "por nome"),
    ("(?=a)b", "(?"),
    ("(?i)excel", "(?"),
    ("[", "não é válida"),
])
def test_expressao_recusada(padrao: str, trecho: str) -> None:
    with pytest.raises(ComponenteInvalido) as erro:
        conferir_expressao(padrao)
    assert trecho in str(erro.value)


def test_expressao_aceita_parenteses_e_classes() -> None:
    conferir_expressao(r"^Microsoft (Office|365) [0-9]+")
    conferir_expressao(r"[(?]literal")
    conferir_expressao(r"C\+\+ \(x64\)")


@pytest.mark.parametrize("mudanca, trecho", [
    ({"chave": "Dominio"}, "chave"),
    ({"tipo": "app"}, "tipo"),
    ({"regras": [{"tipo": "registro", "padrao": "x"}]}, "Tipo de regra"),
    ({"regras": [{"tipo": "programa", "padrao": "x", "extra": 1}]}, "só tipo e padrao"),
    ({"regras": [{"tipo": "programa", "padrao": "x"}] * 11}, "até 10"),
    ({"instalacao": "portal"}, "runtime_chave"),
    ({"runtime_chave": "python"}, "só vale com instalação pelo Portal"),
    ({"sistemas": ["linux"]}, "sistemas"),
    ({"ativo": "sim"}, "ativo"),
    ({"desconhecido": 1}, "Campo desconhecido"),
])
def test_componente_invalido(mudanca: dict, trecho: str) -> None:
    with pytest.raises(ComponenteInvalido) as erro:
        validar_componente({**BASE, **mudanca})
    assert trecho in str(erro.value)


def test_alterar_mantem_o_resto_e_nao_muda_a_chave() -> None:
    atual = validar_componente(BASE)
    alterado = validar_componente({"nome": "Domínio", "ativo": False}, atual=atual)
    assert alterado["regras"] == atual["regras"] and alterado["nome"] == "Domínio" and alterado["ativo"] is False
    with pytest.raises(ComponenteInvalido, match="não muda"):
        validar_componente({"chave": "outro"}, atual=atual)


def test_chaves_pedidas_pelo_manifesto() -> None:
    manifesto = {"requisitos": {"programas": ["excel", {"id": "dominio", "versao": ">=10"}, 3]}}
    assert chaves_pedidas(manifesto) == {"excel", "dominio"}
    assert chaves_pedidas({}) == set()
