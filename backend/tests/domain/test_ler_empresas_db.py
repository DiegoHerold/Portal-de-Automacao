"""O ``empresas.db`` de cada automação vira itens: o formato da Integração Contábil ou as colunas do ``automation.yaml``."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from modules.catalog.domain.itens import previa
from modules.catalog.domain.manifest import ItemSpec
from modules.catalog.infrastructure.repositories.sqlalchemy_itens import ler_empresas_db

DET = ItemSpec(label="Empresa", key="cnpj", label_attribute="razao_social", attributes_schema={
    "type": "object", "required": ["cnpj", "razao_social"],
    "properties": {"cnpj": {"type": "string"}, "razao_social": {"type": "string"}}})


def _banco(tmp_path: Path, *comandos: str) -> bytes:
    arquivo = tmp_path / "empresas.db"
    con = sqlite3.connect(arquivo)
    for comando in comandos:
        con.execute(comando)
    con.commit()
    con.close()
    return arquivo.read_bytes()


def test_banco_do_det_usa_as_colunas_declaradas_no_item(tmp_path: Path) -> None:
    conteudo = _banco(
        tmp_path, "CREATE TABLE empresas (id INTEGER PRIMARY KEY, cnpj TEXT NOT NULL UNIQUE, razao_social TEXT NOT NULL, "
                  "ativo INTEGER NOT NULL DEFAULT 1)",
        "INSERT INTO empresas (cnpj, razao_social, ativo) VALUES ('00123456000101', 'Padaria Sol', 1), "
        "('00123456000202', 'Oficina Norte', 0)")
    linhas = ler_empresas_db(conteudo, DET)
    assert linhas == [
        {"chave": "00123456000101", "rotulo": "Padaria Sol", "grupo": None, "ativo": True,
         "atributos": {"cnpj": "00123456000101", "razao_social": "Padaria Sol"}},
        {"chave": "00123456000202", "rotulo": "Oficina Norte", "grupo": None, "ativo": False,
         "atributos": {"cnpj": "00123456000202", "razao_social": "Oficina Norte"}}]
    resultado = previa({}, linhas, DET)
    assert len(resultado["novos"]) == 2 and not resultado["erros"]


def test_tipos_do_sqlite_seguem_o_que_o_item_declara(tmp_path: Path) -> None:
    spec = ItemSpec(label="Cliente", key="numero", group_attribute="matriz", attributes_schema={
        "type": "object", "properties": {"numero": {"type": "string"}, "simples": {"type": "boolean"},
                                         "email": {"type": "string"}}})
    conteudo = _banco(tmp_path, "CREATE TABLE empresas (numero INTEGER, nome TEXT, matriz INTEGER, simples INTEGER, email TEXT)",
                      "INSERT INTO empresas VALUES (7, 'Filial', 3, 1, NULL), (3, 'Matriz', NULL, 0, 'a@b')")
    assert ler_empresas_db(conteudo, spec) == [
        {"chave": "7", "rotulo": "Filial", "grupo": "3", "ativo": True, "atributos": {"numero": "7", "simples": True}},
        {"chave": "3", "rotulo": "Matriz", "grupo": None, "ativo": True,
         "atributos": {"numero": "3", "simples": False, "email": "a@b"}}]


def test_banco_que_nao_serve_diz_o_motivo(tmp_path: Path) -> None:
    conteudo = _banco(tmp_path, "CREATE TABLE empresas (documento TEXT, razao_social TEXT)")
    with pytest.raises(ValueError, match="não tem a coluna cnpj.*documento, razao_social"):
        ler_empresas_db(conteudo, DET)
    with pytest.raises(ValueError, match="codigo e nome"):
        ler_empresas_db(conteudo)
    with pytest.raises(ValueError, match="não pôde ser lido"):
        ler_empresas_db(b"SQLite format 3\x00" + b"x" * 200, DET)
