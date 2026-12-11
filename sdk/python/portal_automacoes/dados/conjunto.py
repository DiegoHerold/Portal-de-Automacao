"""O conjunto de dados de uma automação, como ele fica na pasta de dados (0.13.0; contrato dados/v1).

``persistencia.arquivos`` do ``automation.yaml`` lista as partes, relativas à pasta de dados. Cada parte é um banco
SQLite (arquivo com o cabeçalho do SQLite ou, ainda inexistente, com ``tecnologia: sqlite`` ou sufixo ``.db``) ou
arquivos comuns (um arquivo ou uma pasta).

A identidade do conjunto (um UUID) e a versão da estrutura ficam **dentro dos dados**:

- em cada banco SQLite, na tabela ``portal_conjunto_de_dados (chave, valor)`` (``identidade`` e ``estrutura``), e a
  estrutura também em ``PRAGMA user_version``;
- nos arquivos comuns, em ``portal-conjunto.json`` na raiz da pasta de dados.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

ARQUIVO_DO_CONJUNTO = "portal-conjunto.json"
FORMATO_DO_CONJUNTO = "biason-conjunto/1"
FORMATO_DO_BACKUP = "biason-backup/1"
TABELA = "portal_conjunto_de_dados"
CABECALHO_SQLITE = b"SQLite format 3\x00"
SUFIXOS_SQLITE = (".db", ".sqlite", ".sqlite3", ".db3")
# O que o SDK cria dentro da pasta de dados para trabalhar: nunca entra num backup nem é trocado na restauração.
PASTAS_DE_TRABALHO = (".protecao", ".restaurando-", ".antigo-", ".backup-")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class ErroDosDados(Exception):
    """Uma operação nos dados não pode seguir: ``codigo`` é o do contrato (``DADOS_*``), ``mensagem`` diz por quê."""

    def __init__(self, codigo: str, mensagem: str) -> None:
        super().__init__(mensagem)
        self.codigo = codigo
        self.mensagem = mensagem


def identidade_valida(valor: Any) -> str | None:
    """O UUID em minúsculas, ou ``None`` se ``valor`` não é um UUID."""
    if not isinstance(valor, str):
        return None
    texto = valor.strip().lower()
    return texto if _UUID.match(texto) else None


def sha256_de(caminho: Path) -> str:
    resumo = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            resumo.update(bloco)
    return resumo.hexdigest()


def descricao_do_arquivo(caminho: Path) -> dict[str, Any]:
    """``{caminho, tamanho, sha256}``: como o resultado da manutenção mostra um arquivo gerado ou conferido."""
    return {"caminho": str(caminho), "tamanho": caminho.stat().st_size, "sha256": sha256_de(caminho)}


def relativo_seguro(texto: str) -> str:
    """O caminho relativo normalizado (com ``/``); recusa absoluto, unidade, ``..`` e a pasta de dados inteira."""
    bruto = str(texto).replace("\\", "/")
    if bruto.startswith("/") or re.match(r"^[A-Za-z]:", bruto):
        raise ErroDosDados("DADOS_PEDIDO_INVALIDO", f"{texto!r}: o caminho precisa ser relativo à pasta de dados")
    partes = [p for p in PurePosixPath(bruto).parts if p not in ("", ".")]
    if not partes or ".." in partes:
        raise ErroDosDados("DADOS_PEDIDO_INVALIDO", f"{texto!r}: caminho fora da pasta de dados (ou a pasta inteira)")
    return "/".join(partes)


def do_portal(relativo: str) -> bool:
    primeiro = relativo.split("/", 1)[0]
    return any(primeiro == p or (p.endswith("-") and primeiro.startswith(p)) for p in PASTAS_DE_TRABALHO)


def e_sqlite(caminho: Path) -> bool:
    try:
        with open(caminho, "rb") as arquivo:
            return arquivo.read(len(CABECALHO_SQLITE)) == CABECALHO_SQLITE
    except OSError:
        return False


@dataclass(frozen=True)
class Parte:
    caminho: str  # relativo à pasta de dados, com /
    sqlite: bool
    pasta: bool

    def em(self, raiz: Path) -> Path:
        return raiz.joinpath(*self.caminho.split("/"))

    def anexos(self, raiz: Path) -> list[Path]:
        """O banco e os arquivos que o SQLite deixa ao lado (-wal, -shm, -journal): trocam juntos."""
        principal = self.em(raiz)
        if not self.sqlite:
            return [principal]
        return [principal] + [principal.with_name(principal.name + s) for s in ("-wal", "-shm", "-journal")]


class Conjunto:
    """As partes do conjunto numa pasta de dados (a real, ou a temporária de um teste de backup)."""

    def __init__(self, pasta: Path | str, persistencia: Mapping[str, Any] | None) -> None:
        self.pasta = Path(pasta)
        self.persistencia = dict(persistencia or {})
        self.tipo = str(self.persistencia.get("tipo") or "nenhuma")
        self.tecnologia = str(self.persistencia.get("tecnologia") or ("arquivos" if self.tipo == "arquivos" else ""))
        declarados = self.persistencia.get("arquivos") or []
        if not isinstance(declarados, list) or not declarados:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", "persistencia.arquivos não lista nenhum arquivo do conjunto: "
                                                        "as rotinas prontas trabalham a partir dela")
        self.partes: list[Parte] = []
        for texto in declarados:
            relativo = relativo_seguro(str(texto))
            if do_portal(relativo) or relativo == ARQUIVO_DO_CONJUNTO:
                raise ErroDosDados("DADOS_PEDIDO_INVALIDO", f"{texto!r} é um nome reservado da pasta de dados")
            self.partes.append(self._parte(relativo, str(texto).endswith(("/", "\\"))))

    def _parte(self, relativo: str, barra_no_fim: bool) -> Parte:
        caminho = self.pasta.joinpath(*relativo.split("/"))
        if barra_no_fim or caminho.is_dir():
            return Parte(relativo, sqlite=False, pasta=True)
        if caminho.is_file() and caminho.stat().st_size > 0:
            return Parte(relativo, sqlite=e_sqlite(caminho), pasta=False)
        return Parte(relativo, sqlite=self.tecnologia == "sqlite" or caminho.suffix.lower() in SUFIXOS_SQLITE,
                     pasta=False)

    @property
    def bancos(self) -> list[Parte]:
        return [p for p in self.partes if p.sqlite]

    @property
    def usa_marca(self) -> bool:
        """Há arquivos comuns (ou o conjunto é só de arquivos): a identidade vai também no ``portal-conjunto.json``."""
        return self.tecnologia == "arquivos" or any(not p.sqlite for p in self.partes)

    @property
    def marca(self) -> Path:
        return self.pasta / ARQUIVO_DO_CONJUNTO

    def presente(self, parte: Parte, raiz: Path | None = None) -> bool:
        caminho = parte.em(raiz or self.pasta)
        if parte.pasta:
            return caminho.is_dir()
        return caminho.is_file() and caminho.stat().st_size > 0

    def presentes(self) -> bool:
        return self.marca.is_file() or any(self.presente(p) for p in self.partes)

    def arquivos(self, raiz: Path | None = None) -> list[tuple[str, Path]]:
        """``(relativo, caminho)`` de cada arquivo comum do conjunto (pastas por inteiro), em ordem."""
        raiz = raiz or self.pasta
        saida: list[tuple[str, Path]] = []
        for parte in self.partes:
            if parte.sqlite or not self.presente(parte, raiz):
                continue
            caminho = parte.em(raiz)
            if caminho.is_file():
                saida.append((parte.caminho, caminho))
                continue
            for dentro in sorted(caminho.rglob("*")):
                if dentro.is_file():
                    saida.append((f"{parte.caminho}/{dentro.relative_to(caminho).as_posix()}", dentro))
        return saida

    def parte_de(self, relativo: str) -> Parte | None:
        """A parte declarada a que ``relativo`` pertence (o próprio arquivo ou algo dentro de uma pasta)."""
        for parte in self.partes:
            if relativo == parte.caminho or (parte.pasta and relativo.startswith(parte.caminho + "/")):
                return parte
        return None

    # -- a marca dos arquivos comuns ------------------------------------------------------------------------------
    def ler_marca(self, raiz: Path | None = None) -> dict[str, Any] | None:
        arquivo = (raiz or self.pasta) / ARQUIVO_DO_CONJUNTO
        if not arquivo.is_file():
            return None
        try:
            dados = json.loads(arquivo.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ErroDosDados("DADOS_INTEGRIDADE", f"{ARQUIVO_DO_CONJUNTO} ilegível: {type(exc).__name__}") from exc
        if not isinstance(dados, dict):
            raise ErroDosDados("DADOS_INTEGRIDADE", f"{ARQUIVO_DO_CONJUNTO} fora do formato")
        return dados

    def gravar_marca(self, identidade: str | None, estrutura: int | None, raiz: Path | None = None) -> None:
        arquivo = (raiz or self.pasta) / ARQUIVO_DO_CONJUNTO
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        temporario = arquivo.with_name(arquivo.name + ".novo")
        temporario.write_text(json.dumps({"formato": FORMATO_DO_CONJUNTO, "identidade": identidade,
                                          "estrutura": estrutura}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporario, arquivo)

    # -- trocar os dados ------------------------------------------------------------------------------------------
    def trocar(self, preparada: Path, partes: list[Parte], marca: bool) -> None:
        """Põe no lugar as ``partes`` (e a marca) que estão em ``preparada``, a pasta de trabalho já conferida, na
        mesma unidade. O que existia vai antes para uma pasta ao lado; deu errado no meio, tudo volta como estava.
        Parte que não está em ``preparada`` fica sem nada (o estado é o da origem)."""
        guarda = Path(tempfile.mkdtemp(dir=self.pasta, prefix=".antigo-"))
        movidos: list[tuple[Path, Path]] = []
        colocados: list[Path] = []
        alvos = [(p.anexos(self.pasta), p.anexos(preparada)) for p in partes]
        if marca:
            alvos.append(([self.marca], [preparada / ARQUIVO_DO_CONJUNTO]))
        try:
            for indice, (atuais, novos) in enumerate(alvos):
                for numero, antigo in enumerate(atuais):
                    if antigo.exists():
                        guardado = guarda / f"{indice}-{numero}"
                        os.replace(antigo, guardado)
                        movidos.append((antigo, guardado))
                for destino, novo in zip(atuais, novos):
                    if novo.exists():
                        destino.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(novo, destino)
                        colocados.append(destino)
        except OSError as exc:
            for colocado in reversed(colocados):
                apagar(colocado)
            for original, guardado in reversed(movidos):
                os.replace(guardado, original)
            shutil.rmtree(guarda, ignore_errors=True)
            raise ErroDosDados("DADOS_ROTINA_FALHOU", "não deu para trocar os dados (arquivo aberto por outro "
                                                      f"programa?): nada mudou ({type(exc).__name__})") from exc
        shutil.rmtree(guarda, ignore_errors=True)

    def apagar_partes(self) -> None:
        """Tira os dados atuais do lugar (inicializar com substituir): a proteção já foi feita por quem pediu."""
        with tempfile.TemporaryDirectory(dir=self.pasta, prefix=".restaurando-") as vazia:
            self.trocar(Path(vazia), self.partes, marca=True)


def apagar(caminho: Path) -> None:
    if caminho.is_dir():
        shutil.rmtree(caminho, ignore_errors=True)
    elif caminho.exists():
        caminho.unlink()
