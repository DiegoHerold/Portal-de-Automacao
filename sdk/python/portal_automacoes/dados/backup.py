"""O arquivo de backup de um conjunto (``biason-backup/1``, 0.13.0): um zip com cada arquivo do conjunto em ``dados/``
(com o caminho relativo à pasta de dados) e o índice ``conjunto.json``:

    {"formato": "biason-backup/1", "identidade": "<uuid>", "estrutura": 3,
     "arquivos": [{"caminho": "dados/empresas.db", "tamanho": 1234, "sha256": "..."}]}

Os bancos SQLite entram pela API de backup (consistente com o banco em uso) e passam no ``integrity_check`` antes de
entrar. Na restauração, cada arquivo é conferido (tamanho e SHA-256) antes de qualquer troca.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from . import sqlite
from .conjunto import ARQUIVO_DO_CONJUNTO, FORMATO_DO_BACKUP, Conjunto, ErroDosDados, relativo_seguro, sha256_de

INDICE = "conjunto.json"
PREFIXO = "dados/"
LIMITE_DO_INDICE = 4 * 1024 * 1024


def gravar(conjunto: Conjunto, destino: Path, identidade: str | None, estrutura: int | None) -> dict[str, Any]:
    """Gera o backup em ``destino`` (primeiro num ``.parcial`` ao lado, trocado no fim) e devolve o índice."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + ".parcial")
    entradas: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(dir=destino.parent, prefix=".backup-") as temporaria:
        copias: list[tuple[str, Path]] = []
        for parte in conjunto.bancos:
            if not conjunto.presente(parte):
                continue
            copia = Path(temporaria) / f"{len(copias)}.db"
            sqlite.copiar(parte.em(conjunto.pasta), copia)
            ok, detalhe = sqlite.integridade(copia)
            if not ok:
                raise ErroDosDados("DADOS_INTEGRIDADE", f"{parte.caminho} não passou no integrity_check: {detalhe}")
            copias.append((parte.caminho, copia))
        copias += conjunto.arquivos()
        if conjunto.marca.is_file():
            copias.append((ARQUIVO_DO_CONJUNTO, conjunto.marca))
        try:
            with zipfile.ZipFile(parcial, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zipado:
                for relativo, caminho in copias:
                    zipado.write(caminho, PREFIXO + relativo)
                    entradas.append({"caminho": relativo, "tamanho": caminho.stat().st_size, "sha256": sha256_de(caminho)})
                indice = {"formato": FORMATO_DO_BACKUP, "identidade": identidade, "estrutura": estrutura,
                          "arquivos": entradas}
                zipado.writestr(INDICE, json.dumps(indice, ensure_ascii=False, indent=2))
            os.replace(parcial, destino)
        except BaseException:
            parcial.unlink(missing_ok=True)
            raise
    return indice


def ler_indice(origem: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(origem) as zipado:
            if zipado.getinfo(INDICE).file_size > LIMITE_DO_INDICE:
                raise ErroDosDados("DADOS_INTEGRIDADE", f"{INDICE} grande demais")
            indice = json.loads(zipado.read(INDICE).decode("utf-8"))
    except KeyError as exc:
        raise ErroDosDados("DADOS_INTEGRIDADE", f"o arquivo não é um backup do Portal (falta o {INDICE})") from exc
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        raise ErroDosDados("DADOS_INTEGRIDADE", f"backup ilegível ({type(exc).__name__})") from exc
    if not isinstance(indice, dict) or indice.get("formato") != FORMATO_DO_BACKUP or not isinstance(indice.get("arquivos"), list):
        raise ErroDosDados("DADOS_INTEGRIDADE", f"o índice do backup não está no formato {FORMATO_DO_BACKUP}")
    return indice


def extrair(origem: Path, conjunto: Conjunto, destino: Path) -> dict[str, Any]:
    """Extrai o backup em ``destino`` conferindo tamanho e SHA-256 de cada arquivo contra o índice. Qualquer diferença
    (arquivo a mais, a menos, alterado ou fora das partes declaradas): ``DADOS_INTEGRIDADE``, sem trocar nada."""
    indice = ler_indice(origem)
    esperados: dict[str, dict[str, Any]] = {}
    for entrada in indice["arquivos"]:
        if not isinstance(entrada, dict) or not isinstance(entrada.get("caminho"), str):
            raise ErroDosDados("DADOS_INTEGRIDADE", "entrada do índice fora do formato")
        try:
            relativo = relativo_seguro(entrada["caminho"])
        except ErroDosDados as exc:
            raise ErroDosDados("DADOS_INTEGRIDADE", f"caminho inválido no backup: {exc.mensagem}") from exc
        if relativo != ARQUIVO_DO_CONJUNTO and conjunto.parte_de(relativo) is None:
            raise ErroDosDados("DADOS_INTEGRIDADE", f"o backup tem {relativo}, fora de persistencia.arquivos")
        esperados[relativo] = entrada
    with zipfile.ZipFile(origem) as zipado:
        nomes = {n for n in zipado.namelist() if not n.endswith("/")} - {INDICE}
        presentes = {n[len(PREFIXO):] for n in nomes if n.startswith(PREFIXO)}
        if nomes != {PREFIXO + p for p in presentes} or presentes != set(esperados):
            raise ErroDosDados("DADOS_INTEGRIDADE", "os arquivos do backup não batem com o índice")
        for relativo, entrada in esperados.items():
            alvo = destino.joinpath(*relativo.split("/"))
            alvo.parent.mkdir(parents=True, exist_ok=True)
            resumo, tamanho, limite = hashlib.sha256(), 0, int(entrada.get("tamanho") or 0)
            with zipado.open(PREFIXO + relativo) as lido, open(alvo, "wb") as gravado:
                for bloco in iter(lambda: lido.read(1024 * 1024), b""):
                    tamanho += len(bloco)
                    if tamanho > limite:
                        break  # maior que o índice diz: alterado (e não deixa um zip enorme encher o disco)
                    resumo.update(bloco)
                    gravado.write(bloco)
            if tamanho != limite or resumo.hexdigest() != entrada.get("sha256"):
                raise ErroDosDados("DADOS_INTEGRIDADE", f"{relativo} no backup não confere com o índice (tamanho ou "
                                                        "SHA-256): o arquivo foi alterado ou corrompido")
    return indice


def copiar_banco_cru(origem: Path, destino: Path) -> None:
    """Copia um banco SQLite de fora (importação) sem mexer nele: o arquivo e o ``-wal`` ao lado, se houver; a cópia
    aplica o WAL quando for aberta."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(origem, destino)
    wal = origem.with_name(origem.name + "-wal")
    if wal.is_file():
        shutil.copyfile(wal, destino.with_name(destino.name + "-wal"))
