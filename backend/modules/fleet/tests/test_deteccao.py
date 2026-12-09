"""Regras de detecção e faixas de versão (Fase 3): os casos comuns ao Portal e ao Agent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules.fleet.domain.deteccao import cabe_na_faixa, detectar, faixa_legivel, maior_versao, numeros_da_versao

CASOS = Path(__file__).resolve().parents[4] / "contracts" / "desired-state" / "v1" / "deteccao-casos.json"
DADOS = json.loads(CASOS.read_text(encoding="utf-8"))


@pytest.mark.parametrize("caso", DADOS["casos"], ids=[c["nome"] for c in DADOS["casos"]])
def test_casos_comuns_de_deteccao(caso: dict) -> None:
    resultado = detectar(caso["requisito"], DADOS["inventario"])
    esperado = caso["esperado"]
    assert resultado.encontrado == esperado["encontrado"], caso["nome"]
    assert resultado.versao == esperado.get("versao"), caso["nome"]
    assert resultado.atende == esperado["atende"], caso["nome"]


@pytest.mark.parametrize("caso", DADOS["versoes"], ids=[f"{c['instalada']} {c['faixa']}" for c in DADOS["versoes"]])
def test_faixas_comuns_de_versao(caso: dict) -> None:
    assert cabe_na_faixa(caso["instalada"], caso["faixa"]) is caso["atende"]


def test_os_casos_cobrem_todos_os_tipos_de_regra() -> None:
    tipos = {r["tipo"] for c in DADOS["casos"] for r in c["requisito"]["regras"]}
    assert {"programa", "executavel", "runtime"} <= tipos


def test_numeros_da_versao() -> None:
    assert numeros_da_versao("16.0.18129.20158") == (16, 0, 18129, 20158)
    assert numeros_da_versao("1.8.0_391") == (1, 8, 0)
    assert numeros_da_versao("2024 R1") == (2024,)
    assert numeros_da_versao("versão") is None
    assert numeros_da_versao(None) is None


def test_faixa_com_versao_desconhecida_nao_atende() -> None:
    assert cabe_na_faixa(None, ">=1") is False
    assert cabe_na_faixa("abc", ">=1") is False


def test_compatível_por_prefixo_e_til() -> None:
    assert cabe_na_faixa("2.1.5", "~=2.1") is True
    assert cabe_na_faixa("3.0", "~=2.1") is False
    assert cabe_na_faixa("2024.3", "==2024.*") is True
    assert cabe_na_faixa("2025.1", "!=2025.*") is False


def test_maior_versao_e_faixa_legivel() -> None:
    assert maior_versao(["9.1", "11.2", None, "abc"]) == "11.2"
    assert faixa_legivel(">=16,<17")
