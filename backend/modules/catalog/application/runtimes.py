"""Os runtimes das automações (Fase 5 do plano do Agent): o Python que o Agent instala na máquina.

Cada versão fica em ``<pasta>/<chave>/<versao>/`` (``runtime.zip`` + ``manifesto-assinado.json``), assinada no PC de
quem publica com a chave de conteúdo (``tools/publicacao/publicacao.py assinar-runtime``). O Portal só entrega a versão
que passa na cadeia inteira (raiz → declaração vigente → manifesto do tipo ``runtime`` com a mesma chave e versão da
pasta → pacote e cada arquivo); o Agent confere tudo de novo com a raiz dele. Qual versão uma automação usa vem do
pacote assinado dela (``.python-version``), nunca do Portal.

Agent 0.5.0 (ADR-068): a área Runtimes do Portal prepara o Python a partir do arquivo oficial do python-build-standalone
(sem rodar nada no servidor), assina com a chave de conteúdo do Portal e descontinua versões. O preparo grava
``runtime.zip`` e ``manifesto-pendente.json``; a assinatura troca o pendente pelo ``manifesto-assinado.json`` e só fica
se passar na mesma conferência que libera a versão para as máquinas. Descontinuar grava ``descontinuado.json``: a versão
deixa de ir para máquinas novas (a prévia da distribuição avisa) e as máquinas que já têm continuam com ela.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
import threading
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any, Callable

from modules.shared.infrastructure import confianca

NOME_DO_PACOTE = "runtime.zip"
NOME_DO_ENVELOPE = "manifesto-assinado.json"
NOME_DO_PENDENTE = "manifesto-pendente.json"
NOME_DA_DESCONTINUACAO = "descontinuado.json"
CHAVE_DO_PYTHON = "python"
FORMATO_MANIFESTO = "biason-release/1"
# As mesmas regras de ``tools/publicacao/publicacao.py`` (assinar-runtime): o teste confere que não divergem.
FORA_DO_RUNTIME = ("lib/test", "lib/idlelib", "lib/tkinter", "lib/turtledemo", "lib/site-packages", "include", "libs",
                   "scripts", "tcl", "share", "doc", "tools")
MAXIMO_DE_ARQUIVOS = 5000
DATA_FIXA_DO_ZIP = (1980, 1, 1, 0, 0, 0)
# O arquivo oficial (install_only) tem ~40 MB comprimido e ~150 MB aberto; o limite barra bomba de compressão.
MAXIMO_DO_ARQUIVO_ENVIADO = 300 * 1024 * 1024
MAXIMO_ABERTO = 1024 * 1024 * 1024
MAXIMO_DE_ENTRADAS_NO_ARQUIVO = 20000
_PY_VERSION = re.compile(rb'#define\s+PY_VERSION\s+"([0-9]+\.[0-9]+\.[0-9]+)"')
_VERSAO_EXATA = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
# A conferência de uma pasta vale por 10 min (ou até um dos arquivos, a declaração ou a raiz mudarem).
VALIDADE_DA_CONFERENCIA = timedelta(minutes=10)
_CHAVE = re.compile(r"^[a-z][a-z0-9]*([._-][a-z0-9]+)*$")

_conferidas: dict[tuple[Any, ...], tuple["RuntimeNoProjeto", datetime]] = {}
_trava = threading.Lock()


class RuntimeNaoEncontrado(LookupError):
    pass


class RuntimeRecusado(ValueError):
    """Preparo, assinatura ou descontinuação recusados, com a causa em português e o status HTTP."""

    def __init__(self, mensagem: str, status: int = 422, codigo: str | None = None) -> None:
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo


@dataclass(frozen=True)
class RuntimeNoProjeto:
    chave: str
    versao: str
    recusa: str | None = None
    detalhe: str | None = None
    tamanho: int | None = None

    @property
    def valido(self) -> bool:
        return self.recusa is None


@dataclass(frozen=True)
class VersaoDoRuntime:
    """O que a área Runtimes mostra de uma pasta: a situação, a assinatura e o preparo (nunca o pacote)."""

    chave: str
    versao: str
    situacao: str  # pronto | aguardando_assinatura | descontinuado | recusado
    recusa: str | None = None
    detalhe: str | None = None
    tamanho: int | None = None
    sha256: str | None = None
    key_id: str | None = None
    assinado_em: str | None = None
    preparo: dict[str, Any] | None = None
    descontinuado: dict[str, Any] | None = None
    arquivos: int | None = None
    extras: dict[str, Any] = field(default_factory=dict)


def no_runtime(caminho: str) -> bool:
    """Se o arquivo (relativo, com '/') entra no ``runtime.zip``."""
    minusculo = caminho.lower()
    if "__pycache__" in minusculo.split("/") or minusculo.endswith((".pyc", ".pdb")):
        return False
    return not any(minusculo == fora or minusculo.startswith(fora + "/") for fora in FORA_DO_RUNTIME)


def _agora_iso(agora: datetime) -> str:
    return agora.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ler_objeto(caminho: Path) -> dict[str, Any] | None:
    try:
        documento = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return documento if isinstance(documento, dict) else None


def _gravar_atomico(caminho: Path, conteudo: bytes) -> None:
    temporario = caminho.with_name(caminho.name + ".parcial")
    temporario.write_bytes(conteudo)
    os.replace(temporario, caminho)


def _assinatura_do_arquivo(caminho: Path) -> tuple[int, int] | None:
    try:
        estado = caminho.stat()
    except OSError:
        return None
    return estado.st_mtime_ns, estado.st_size


class RuntimesDoProjeto:
    def __init__(self, pasta: Path, *, declaracao: Callable[[], tuple[str | None, int]],
                 raiz: Callable[[], str | None] = confianca.carregar_raiz,
                 agora: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.pasta = pasta
        self._declaracao = declaracao
        self._raiz = raiz
        self._agora = agora

    def conferir(self, chave: str, versao: str) -> RuntimeNoProjeto:
        """A versão da pasta, conferida pela cadeia inteira. Nome fora do formato não chega ao disco."""
        if not _CHAVE.fullmatch(chave) or len(chave) > 120 or not confianca.eh_versao(versao) or "+" in versao:
            return RuntimeNoProjeto(chave[:120], versao[:64], "NOME_INVALIDO", "chave ou versão fora do formato")
        envelope = self.pasta / chave / versao / NOME_DO_ENVELOPE
        pacote = self.pasta / chave / versao / NOME_DO_PACOTE
        descontinuacao = self.pasta / chave / versao / NOME_DA_DESCONTINUACAO
        texto, sequencia = self._declaracao()
        raiz = self._raiz()
        marca = (str(self.pasta), chave, versao, _assinatura_do_arquivo(envelope), _assinatura_do_arquivo(pacote),
                 _assinatura_do_arquivo(descontinuacao), hash(texto), sequencia, hash(raiz))
        agora = self._agora()
        with _trava:
            guardada = _conferidas.get(marca)
        if guardada is not None and agora - guardada[1] < VALIDADE_DA_CONFERENCIA:
            return guardada[0]
        resultado = self._conferir_agora(chave, versao, envelope, pacote, texto, sequencia, raiz, agora)
        with _trava:
            _conferidas[marca] = (resultado, agora)
        return resultado

    @staticmethod
    def _conferir_agora(chave: str, versao: str, envelope: Path, pacote: Path, declaracao: str | None, sequencia: int,
                        raiz: str | None, agora: datetime) -> RuntimeNoProjeto:
        if not envelope.is_file() or not pacote.is_file():
            return RuntimeNoProjeto(chave, versao, "PASTA_INCOMPLETA", f"falta {NOME_DO_ENVELOPE} ou {NOME_DO_PACOTE}")
        if raiz is None:
            return RuntimeNoProjeto(chave, versao, confianca.Recusa.RAIZ_INVALIDA.value, "a raiz ainda não foi criada")
        if declaracao is None:
            return RuntimeNoProjeto(chave, versao, "SEM_DECLARACAO", "nenhuma declaração de chaves recebida")
        try:
            documento = confianca.ler_json(envelope.read_bytes())
            verificado = confianca.verificar_publicacao(documento, pacote, declaracao=declaracao, raiz=raiz, agora=agora,
                                                        sequencia_vista=sequencia)
        except confianca.PublicacaoRecusada as exc:
            return RuntimeNoProjeto(chave, versao, exc.codigo.value, exc.detalhe)
        except OSError as exc:
            return RuntimeNoProjeto(chave, versao, "PASTA_INCOMPLETA", str(exc))
        if (verificado.tipo, verificado.chave, verificado.versao) != ("runtime", chave, versao):
            return RuntimeNoProjeto(chave, versao, "OUTRA_VERSAO",
                                    f"o manifesto é de {verificado.tipo} {verificado.chave} {verificado.versao}")
        if (envelope.parent / NOME_DA_DESCONTINUACAO).is_file():
            motivo = (_ler_objeto(envelope.parent / NOME_DA_DESCONTINUACAO) or {}).get("motivo")
            return RuntimeNoProjeto(chave, versao, "DESCONTINUADO", f"descontinuado no Portal{': ' + motivo if motivo else ''}",
                                    tamanho=verificado.pacote_tamanho)
        return RuntimeNoProjeto(chave, versao, tamanho=verificado.pacote_tamanho)

    def abrir(self, chave: str, versao: str) -> tuple[bytes, Path]:
        """O envelope e o pacote de uma versão válida (o Agent confere tudo de novo)."""
        conferido = self.conferir(chave, versao)
        if not conferido.valido:
            raise RuntimeNaoEncontrado(f"{chave} {versao}: {conferido.recusa} ({conferido.detalhe})")
        pasta = self.pasta / chave / versao
        return (pasta / NOME_DO_ENVELOPE).read_bytes(), pasta / NOME_DO_PACOTE

    # -- Agent 0.5.0: a área Runtimes do Portal (ADR-068) ------------------------------------------------------------
    def listar(self) -> list[VersaoDoRuntime]:
        """Cada pasta ``<chave>/<versao>/``: assinada (conferida pela cadeia), aguardando assinatura ou incompleta."""
        saida: list[VersaoDoRuntime] = []
        if not self.pasta.is_dir():
            return saida
        for pasta_da_chave in sorted(p for p in self.pasta.iterdir() if p.is_dir() and _CHAVE.fullmatch(p.name)):
            versoes = [p for p in pasta_da_chave.iterdir() if p.is_dir() and confianca.eh_versao(p.name) and "+" not in p.name]
            for pasta in sorted(versoes, key=lambda p: tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", p.name)),
                                reverse=True):
                saida.append(self._descrever(pasta_da_chave.name, pasta.name, pasta))
        return saida

    def _descrever(self, chave: str, versao: str, pasta: Path) -> VersaoDoRuntime:
        descontinuado = _ler_objeto(pasta / NOME_DA_DESCONTINUACAO)
        if (pasta / NOME_DO_ENVELOPE).is_file():
            conferido = self.conferir(chave, versao)
            manifesto = ((_ler_objeto(pasta / NOME_DO_ENVELOPE) or {}).get("manifesto") or {})
            assinaturas = (_ler_objeto(pasta / NOME_DO_ENVELOPE) or {}).get("assinaturas") or [{}]
            pacote = manifesto.get("pacote") or {}
            if conferido.valido:
                situacao = "pronto"
            elif conferido.recusa == "DESCONTINUADO":
                situacao = "descontinuado"
            else:
                situacao = "recusado"
            return VersaoDoRuntime(chave, versao, situacao, None if conferido.valido else conferido.recusa,
                                   conferido.detalhe, pacote.get("tamanho"), pacote.get("sha256"),
                                   (assinaturas[0] or {}).get("key_id"), manifesto.get("publicado_em"),
                                   descontinuado=descontinuado, arquivos=len(manifesto.get("arquivos") or []) or None)
        pendente = _ler_objeto(pasta / NOME_DO_PENDENTE)
        if pendente is not None and (pasta / NOME_DO_PACOTE).is_file():
            pacote = pendente.get("pacote") or {}
            return VersaoDoRuntime(chave, versao, "aguardando_assinatura", tamanho=pacote.get("tamanho"),
                                   sha256=pacote.get("sha256"), arquivos=len(pendente.get("arquivos") or []) or None,
                                   preparo={k: pendente.get(k) for k in ("preparado_em", "preparado_por", "origem")})
        return VersaoDoRuntime(chave, versao, "recusado", "PASTA_INCOMPLETA",
                               f"falta {NOME_DO_ENVELOPE} (ou {NOME_DO_PENDENTE}) e {NOME_DO_PACOTE}")

    def preparar_python(self, arquivo: IO[bytes], nome_do_arquivo: str, versao: str, por: str) -> VersaoDoRuntime:
        """Do ``cpython-<versao>+<data>-x86_64-pc-windows-msvc-install_only.tar.gz`` oficial: abre numa pasta
        temporária (sem link, sem caminho fora dela), confere a versão pelo ``include/patchlevel.h`` (nada é
        executado), tira o que a máquina não usa e grava ``runtime.zip`` e ``manifesto-pendente.json``."""
        if not _VERSAO_EXATA.fullmatch(versao or ""):
            raise RuntimeRecusado("Informe a versão exata do Python, por exemplo 3.12.10.")
        destino = self.pasta / CHAVE_DO_PYTHON / versao
        if (destino / NOME_DO_ENVELOPE).exists():
            raise RuntimeRecusado(f"O Python {versao} já está assinado: versão publicada não muda.", 409, "JA_PUBLICADA")
        if (destino / NOME_DO_PENDENTE).exists():
            raise RuntimeRecusado(f"Já há um preparo do Python {versao} esperando assinatura: descarte antes.", 409,
                                  "JA_PREPARADA")
        self.pasta.mkdir(parents=True, exist_ok=True)
        trabalho = Path(tempfile.mkdtemp(prefix=".preparo-", dir=self.pasta))
        try:
            recebido = trabalho / "recebido.tar.gz"
            resumo = hashlib.sha256()
            total = 0
            with recebido.open("wb") as saida:
                while bloco := arquivo.read(1024 * 1024):
                    total += len(bloco)
                    if total > MAXIMO_DO_ARQUIVO_ENVIADO:
                        raise RuntimeRecusado("O arquivo passa de 300 MB: envie o install_only.tar.gz oficial.", 413)
                    resumo.update(bloco)
                    saida.write(bloco)
            aberto = trabalho / "aberto"
            self._abrir_tar(recebido, aberto)
            raiz = aberto / "python"
            if not (raiz / "python.exe").is_file():
                raise RuntimeRecusado("O arquivo não tem python/python.exe: use o install_only do Windows x64 "
                                      "(x86_64-pc-windows-msvc) do python-build-standalone.")
            try:
                encontrado = _PY_VERSION.search((raiz / "include" / "patchlevel.h").read_bytes())
            except OSError:
                encontrado = None
            if encontrado is None:
                raise RuntimeRecusado("Não achei a versão do Python no arquivo (include/patchlevel.h).")
            if encontrado.group(1).decode() != versao:
                raise RuntimeRecusado(f"O arquivo é do Python {encontrado.group(1).decode()}, não {versao}.")
            incluidos = sorted((p for p in raiz.rglob("*") if p.is_file() and no_runtime(p.relative_to(raiz).as_posix())),
                               key=lambda p: p.relative_to(raiz).as_posix())
            if not incluidos or len(incluidos) > MAXIMO_DE_ARQUIVOS:
                raise RuntimeRecusado(f"O Python preparado teria {len(incluidos)} arquivos (de 1 a {MAXIMO_DE_ARQUIVOS}).")
            pacote_parcial = trabalho / NOME_DO_PACOTE
            lista = []
            with zipfile.ZipFile(pacote_parcial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zip_:
                for caminho in incluidos:
                    relativo = caminho.relative_to(raiz).as_posix()
                    conteudo = caminho.read_bytes()
                    info = zipfile.ZipInfo(relativo, date_time=DATA_FIXA_DO_ZIP)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o644 << 16
                    zip_.writestr(info, conteudo)
                    lista.append({"caminho": relativo, "sha256": hashlib.sha256(conteudo).hexdigest(), "tamanho": len(conteudo)})
            dados = pacote_parcial.read_bytes()
            pendente = {
                "formato": "biason-runtime-pendente/1", "chave": CHAVE_DO_PYTHON, "versao": versao,
                "pacote": {"sha256": hashlib.sha256(dados).hexdigest(), "tamanho": len(dados)}, "arquivos": lista,
                "preparado_em": _agora_iso(self._agora()), "preparado_por": por,
                "origem": {"arquivo": Path(nome_do_arquivo or "").name[:200], "sha256": resumo.hexdigest(), "tamanho": total},
            }
            destino.mkdir(parents=True, exist_ok=True)
            os.replace(pacote_parcial, destino / NOME_DO_PACOTE)
            _gravar_atomico(destino / NOME_DO_PENDENTE, json.dumps(pendente, ensure_ascii=False, indent=2).encode("utf-8"))
        finally:
            shutil.rmtree(trabalho, ignore_errors=True)
        return self._descrever(CHAVE_DO_PYTHON, versao, destino)

    @staticmethod
    def _abrir_tar(arquivo: Path, destino: Path) -> None:
        try:
            with tarfile.open(arquivo, "r:*") as tar:
                membros = []
                aberto = 0
                for membro in tar:
                    membros.append(membro)
                    aberto += max(membro.size, 0)
                    if len(membros) > MAXIMO_DE_ENTRADAS_NO_ARQUIVO or aberto > MAXIMO_ABERTO:
                        raise RuntimeRecusado("O arquivo é grande demais quando aberto: envie o install_only oficial.", 413)
                # filtro "data": nada de link, caminho absoluto, "..", dispositivo ou permissão especial
                tar.extractall(destino, members=membros, filter="data")
        except (tarfile.TarError, OSError, EOFError) as exc:
            raise RuntimeRecusado(f"Não deu para abrir o arquivo como .tar.gz ({type(exc).__name__}).") from exc

    def manifesto_para_assinar(self, chave: str, versao: str) -> dict[str, Any]:
        """O manifesto do preparo, com a hora de agora, depois de conferir o ``runtime.zip`` com o pendente."""
        pasta = self._pasta_existente(chave, versao)
        if (pasta / NOME_DO_ENVELOPE).exists():
            raise RuntimeRecusado(f"O {chave} {versao} já está assinado: versão publicada não muda.", 409, "JA_PUBLICADA")
        pendente = _ler_objeto(pasta / NOME_DO_PENDENTE)
        if pendente is None:
            raise RuntimeRecusado(f"Não há preparo do {chave} {versao} esperando assinatura.", 404, "SEM_PREPARO")
        try:
            dados = (pasta / NOME_DO_PACOTE).read_bytes()
        except OSError as exc:
            raise RuntimeRecusado(f"O {NOME_DO_PACOTE} do preparo sumiu: prepare de novo.", 409, "PASTA_INCOMPLETA") from exc
        pacote = pendente.get("pacote") or {}
        if hashlib.sha256(dados).hexdigest() != pacote.get("sha256") or len(dados) != pacote.get("tamanho"):
            raise RuntimeRecusado(f"O {NOME_DO_PACOTE} mudou depois do preparo: descarte e prepare de novo.", 409,
                                  "HASH_DIFERENTE")
        return {"formato": FORMATO_MANIFESTO, "tipo": "runtime", "chave": chave, "versao": versao, "versao_minima": "0.0.0",
                "publicado_em": _agora_iso(self._agora()), "pacote": {"sha256": pacote["sha256"], "tamanho": pacote["tamanho"]},
                "arquivos": pendente.get("arquivos") or []}

    def gravar_assinado(self, chave: str, versao: str, envelope: bytes) -> VersaoDoRuntime:
        """Grava o envelope e confere pela cadeia inteira; recusado, nada fica (o preparo continua)."""
        pasta = self._pasta_existente(chave, versao)
        destino = pasta / NOME_DO_ENVELOPE
        _gravar_atomico(destino, envelope)
        conferido = self.conferir(chave, versao)
        if not conferido.valido:
            destino.unlink(missing_ok=True)
            raise RuntimeRecusado(f"A assinatura não passou na conferência: {conferido.detalhe}", 409, conferido.recusa)
        (pasta / NOME_DO_PENDENTE).unlink(missing_ok=True)
        return self._descrever(chave, versao, pasta)

    def descartar_preparo(self, chave: str, versao: str) -> None:
        pasta = self._pasta_existente(chave, versao)
        if (pasta / NOME_DO_ENVELOPE).exists():
            raise RuntimeRecusado(f"O {chave} {versao} já está assinado: descontinue em vez de descartar.", 409, "JA_PUBLICADA")
        shutil.rmtree(pasta)

    def descontinuar(self, chave: str, versao: str, por: str, motivo: str | None) -> VersaoDoRuntime:
        pasta = self._pasta_existente(chave, versao)
        if not (pasta / NOME_DO_ENVELOPE).exists():
            raise RuntimeRecusado("Só uma versão assinada é descontinuada; um preparo se descarta.", 409, "SEM_ASSINATURA")
        documento = {"em": _agora_iso(self._agora()), "por": por, "motivo": (motivo or "").strip()[:300] or None}
        _gravar_atomico(pasta / NOME_DA_DESCONTINUACAO, json.dumps(documento, ensure_ascii=False).encode("utf-8"))
        return self._descrever(chave, versao, pasta)

    def reativar(self, chave: str, versao: str) -> VersaoDoRuntime:
        pasta = self._pasta_existente(chave, versao)
        (pasta / NOME_DA_DESCONTINUACAO).unlink(missing_ok=True)
        return self._descrever(chave, versao, pasta)

    def _pasta_existente(self, chave: str, versao: str) -> Path:
        if not _CHAVE.fullmatch(chave or "") or not confianca.eh_versao(versao) or "+" in versao:
            raise RuntimeRecusado("Chave ou versão fora do formato.", 404, "NOME_INVALIDO")
        pasta = self.pasta / chave / versao
        if not pasta.is_dir():
            raise RuntimeRecusado(f"Não há {chave} {versao} na área Runtimes.", 404, "NAO_ENCONTRADO")
        return pasta
