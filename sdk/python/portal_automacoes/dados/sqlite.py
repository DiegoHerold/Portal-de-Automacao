"""SQLite nas rotinas de manutenção (0.13.0): backup consistente, integridade e a marca do conjunto dentro do banco.

- ``copiar``: backup pela API de backup do SQLite, com o banco em uso (outras conexões podem estar gravando): a cópia
  é de um instante só, nunca um arquivo copiado pela metade.
- ``integridade``: ``PRAGMA integrity_check``.
- ``ler_marca`` / ``gravar_marca``: a identidade e a estrutura na tabela ``portal_conjunto_de_dados`` e a estrutura
  também em ``PRAGMA user_version``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .conjunto import TABELA

ESPERA_S = 30.0  # quanto esperar por uma trava de outra conexão


def conectar(caminho: Path, *, so_leitura: bool = False) -> sqlite3.Connection:
    """Conexão em modo autocommit (as transações são explícitas: ``BEGIN IMMEDIATE`` ... ``COMMIT``). ``so_leitura``:
    só abre banco que já existe (nunca cria um arquivo vazio); quem chama não grava. Não usa ``mode=ro`` porque um
    banco em WAL às vezes não abre assim."""
    if so_leitura:
        return sqlite3.connect(f"{Path(caminho).resolve().as_uri()}?mode=rw", uri=True, timeout=ESPERA_S,
                               isolation_level=None)
    return sqlite3.connect(str(caminho), timeout=ESPERA_S, isolation_level=None)


def versao_do_usuario(conexao: sqlite3.Connection) -> int:
    return int(conexao.execute("PRAGMA user_version").fetchone()[0])


def ler_marca(caminho: Path) -> tuple[str | None, int | None]:
    """``(identidade, estrutura)`` gravadas no banco. Sem a tabela: ``(None, user_version ou None)``."""
    conexao = conectar(caminho, so_leitura=True)
    try:
        return marca_da_conexao(conexao)
    finally:
        conexao.close()


def marca_da_conexao(conexao: sqlite3.Connection) -> tuple[str | None, int | None]:
    versao = versao_do_usuario(conexao)
    tem = conexao.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (TABELA,)).fetchone()
    if not tem:
        return None, versao or None
    valores = dict(conexao.execute(f"SELECT chave, valor FROM {TABELA}").fetchall())
    estrutura = valores.get("estrutura")
    try:
        estrutura = int(estrutura) if estrutura is not None else (versao or None)
    except ValueError:
        estrutura = versao or None
    return valores.get("identidade"), estrutura


def gravar_marca(conexao: sqlite3.Connection, identidade: str | None, estrutura: int | None) -> None:
    """Grava a marca na transação em andamento de ``conexao`` (quem chama abre e confirma)."""
    conexao.execute(f"CREATE TABLE IF NOT EXISTS {TABELA} (chave TEXT PRIMARY KEY, valor TEXT)")
    if identidade is not None:
        conexao.execute(f"INSERT OR REPLACE INTO {TABELA} (chave, valor) VALUES ('identidade', ?)", (identidade,))
    if estrutura is not None:
        conexao.execute(f"INSERT OR REPLACE INTO {TABELA} (chave, valor) VALUES ('estrutura', ?)", (str(int(estrutura)),))
        conexao.execute(f"PRAGMA user_version = {int(estrutura)}")


def marcar(caminho: Path, identidade: str | None, estrutura: int | None) -> None:
    """Abre (ou cria) o banco e grava a marca numa transação. Nada mais no banco muda."""
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    conexao = conectar(caminho)
    try:
        conexao.execute("BEGIN IMMEDIATE")
        try:
            gravar_marca(conexao, identidade, estrutura)
            conexao.execute("COMMIT")
        except BaseException:
            if conexao.in_transaction:
                conexao.execute("ROLLBACK")
            raise
    finally:
        conexao.close()


def integridade(caminho: Path) -> tuple[bool, str]:
    """``PRAGMA integrity_check``: ``(True, "ok")`` ou ``(False, os primeiros problemas)``."""
    try:
        conexao = conectar(caminho, so_leitura=True)
        try:
            linhas = [str(l[0]) for l in conexao.execute("PRAGMA integrity_check").fetchmany(5)]
        finally:
            conexao.close()
    except sqlite3.DatabaseError as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return linhas == ["ok"], "; ".join(linhas)[:400]


def copiar(origem: Path, destino: Path) -> None:
    """Backup consistente de ``origem`` em ``destino`` (arquivo novo), com o banco em uso."""
    Path(destino).parent.mkdir(parents=True, exist_ok=True)
    fonte = sqlite3.connect(str(origem), timeout=ESPERA_S)
    try:
        alvo = sqlite3.connect(str(destino))
        try:
            fonte.backup(alvo)  # de uma vez: o SQLite segura uma leitura só, e a cópia é daquele instante
        finally:
            alvo.close()
    finally:
        fonte.close()
