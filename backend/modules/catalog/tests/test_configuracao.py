"""Configuração da automação (Fase 4): campos do automation.yaml, conferência dos valores e o que vai a cada versão."""

from __future__ import annotations

import pytest

from modules.catalog.domain.configuracao import (
    ConfiguracaoInvalida,
    campos_do_manifesto,
    chaves_alteradas,
    conferir_valores,
    para_a_versao,
)

MANIFESTO = {
    "configuracao": [
        {"chave": "pasta", "rotulo": "Pasta", "tipo": "pasta", "obrigatorio": True},
        {"chave": "limite", "rotulo": "Limite", "tipo": "inteiro", "padrao": 5},
        {"chave": "taxa", "rotulo": "Taxa", "tipo": "numero"},
        {"chave": "modo", "rotulo": "Modo", "tipo": "lista", "opcoes": ["rapido", "completo"]},
        {"chave": "nivel", "rotulo": "Nível", "tipo": "lista", "opcoes": [1, 2]},
        {"chave": "ativo", "rotulo": "Ativo", "tipo": "sim_nao"},
        {"chave": "extra", "rotulo": "Extra", "tipo": "json"},
        {"chave": "aviso", "rotulo": "E-mail", "tipo": "email"},
        {"chave": "pasta", "rotulo": "Repetida", "tipo": "texto"},
        {"chave": "Invalida", "rotulo": "Chave inválida"},
        {"chave": "token", "rotulo": "Token"},
    ],
    "segredos": [{"chave": "token"}, {"chave": "sistema", "campos": ["usuario", "senha"]}],
}


def test_campos_descartam_repetido_invalido_e_segredo() -> None:
    campos = campos_do_manifesto(MANIFESTO)
    assert [c.chave for c in campos] == ["pasta", "limite", "taxa", "modo", "nivel", "ativo", "extra", "aviso"]
    assert campos[0].publico() == {"chave": "pasta", "rotulo": "Pasta", "tipo": "pasta", "obrigatorio": True,
                                   "padrao": None, "opcoes": [], "ajuda": None}
    assert campos_do_manifesto({}) == [] and campos_do_manifesto(None) == []


def test_conferir_converte_no_tipo_e_ignora_vazio() -> None:
    campos = campos_do_manifesto(MANIFESTO)
    valores = conferir_valores(campos, {"pasta": "  C:\\Dominio ", "limite": "7", "taxa": "1,5", "modo": "rapido",
                                        "nivel": "2", "ativo": "não", "extra": '{"a": [1]}', "aviso": ""})
    assert valores == {"pasta": "C:\\Dominio", "limite": 7, "taxa": 1.5, "modo": "rapido", "nivel": 2, "ativo": False,
                       "extra": {"a": [1]}}
    assert conferir_valores(campos, None) == {}


def test_conferir_recusa_por_campo() -> None:
    campos = campos_do_manifesto(MANIFESTO)
    with pytest.raises(ConfiguracaoInvalida) as erro:
        conferir_valores(campos, {"pasta": "x" * 4001, "limite": "1.5", "taxa": "abc", "modo": "lento", "nivel": "3",
                                  "ativo": "talvez", "extra": "{", "aviso": "nao-e-email", "token": "abc", "outro": 1})
    assert set(erro.value.campos) == {"pasta", "limite", "taxa", "modo", "nivel", "ativo", "extra", "aviso", "token",
                                      "outro"}
    assert erro.value.campos["pasta"] == "até 4000 caracteres"
    assert erro.value.campos["token"] == "campo não declarado na configuração desta automação"
    with pytest.raises(ConfiguracaoInvalida):
        conferir_valores(campos, ["pasta"])


def test_para_a_versao_junta_geral_e_maquina_so_com_os_campos_da_versao() -> None:
    geral = {"pasta": "C:\\Geral", "limite": 3, "antigo": "fica de fora"}
    maquina = {"pasta": "D:\\Maquina"}
    assert para_a_versao(MANIFESTO, geral, maquina) == {"valores": {"pasta": "D:\\Maquina", "limite": 3}}
    assert para_a_versao(MANIFESTO, None, None) == {"valores": {}}
    assert para_a_versao({"configuracao": []}, geral, maquina) is None
    # O campo mudou de tipo nesta versão: o valor que não serve fica de fora (o Agent avisa se for obrigatório).
    outra = {"configuracao": [{"chave": "limite", "rotulo": "Limite", "tipo": "sim_nao"}]}
    assert para_a_versao(outra, geral, None) == {"valores": {}}


def test_chaves_alteradas() -> None:
    assert chaves_alteradas({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4}) == ["b", "c"]
    assert chaves_alteradas({"a": 1}, {}) == ["a"]
    assert chaves_alteradas(None, None) == []
