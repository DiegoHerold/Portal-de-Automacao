"""Automação instalada criada pelo Portal: chave a partir do nome e manifesto mínimo válido."""

from __future__ import annotations

import pytest

from modules.catalog.application.instalada import chave_de, conferir, manifesto
from modules.catalog.domain.errors import CatalogValidationError
from modules.catalog.domain.manifest import parse_automation_manifest


@pytest.mark.parametrize("nome, chave", [
    ("Integração Contábil · Folha", "integracao-contabil-folha"),
    ("  eCAC  --  Caixa Postal ", "ecac-caixa-postal"),
    ("2ª via de boletos", "a-2a-via-de-boletos"),
    ("!!!", "automacao"),
])
def test_chave_sai_do_nome(nome: str, chave: str) -> None:
    assert chave_de(nome) == chave


@pytest.mark.parametrize("modo, interno", [("tela", "interactive"), ("navegador", "browser"), ("segundo_plano", "background")])
def test_manifesto_minimo_e_valido(modo: str, interno: str) -> None:
    lido, validacao = parse_automation_manifest(manifesto("dfe.consulta", "Consulta DF-e", None, modo, 3600))
    assert validacao.is_valid, validacao.to_payload()
    assert (lido.entrypoint_type, lido.execution.mode, lido.execution.timeout_seconds, lido.version) == (
        "externa", interno, 3600, "1.0.0")
    assert lido.items is None and lido.steps == ()  # o resto a automação informa ao se conectar


def test_conferir_os_campos_da_tela() -> None:
    assert conferir({"nome": " Folha ", "categoria_id": 3}) == {
        "nome": "Folha", "categoria_id": 3, "modo": "tela", "tempo_maximo_s": 12 * 3600, "descricao": None}
    for ruim in ({"nome": "ab", "categoria_id": 1}, {"nome": "Folha", "categoria_id": True},
                 {"nome": "Folha", "categoria_id": 1, "tempo_maximo_horas": 73}):
        with pytest.raises(CatalogValidationError):
            conferir(ruim)
