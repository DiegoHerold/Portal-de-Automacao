"""Adapta o banco declarado pela automação ao leitor de itens existente do Catalog."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from typing import Any

from modules.catalog.infrastructure.repositories.sqlalchemy_itens import ler_empresas_db


def ler_cadastro_db(conteudo: bytes, spec: Any = None) -> list[dict[str, Any]]:
    try:
        return _ler_cadastro_db(conteudo, spec)
    except sqlite3.Error as exc:
        raise ValueError(f"O cadastro SQLite não pôde ser lido: {exc}") from exc


def _ler_cadastro_db(conteudo: bytes, spec: Any) -> list[dict[str, Any]]:
    if not conteudo.startswith(b"SQLite format 3\x00"):
        raise ValueError("O arquivo do cadastro não é um banco SQLite")
    with tempfile.TemporaryDirectory(prefix="cadastro_automacao_") as pasta:
        arquivo = Path(pasta) / "cadastro.db"
        arquivo.write_bytes(conteudo)
        with closing(sqlite3.connect(arquivo)) as banco:
            tabelas = [r[0] for r in banco.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            if "empresas" not in tabelas:
                if spec is None:
                    raise ValueError("O banco não tem empresas e a automação não declarou a chave dos itens")
                obrigatorias = set((spec.attributes_schema or {}).get("required") or []) | {spec.key}
                candidatas = []
                for tabela in tabelas:
                    if tabela.startswith(("sqlite_", "portal_")):
                        continue
                    identificador = '"' + tabela.replace('"', '""') + '"'
                    colunas = {r[1] for r in banco.execute(f"PRAGMA table_info({identificador})")}
                    if obrigatorias <= colunas:
                        candidatas.append(identificador)
                if len(candidatas) != 1:
                    raise ValueError("O banco deve ter uma única tabela compatível com os itens declarados pela automação")
                banco.execute(f"ALTER TABLE {candidatas[0]} RENAME TO empresas")
                banco.commit()
        # Só a cópia temporária é adaptada; validação, tipos e regras continuam no leitor do Catalog.
        return ler_empresas_db(arquivo.read_bytes(), spec)
