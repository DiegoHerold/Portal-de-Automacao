"""Os runtimes das automações (Fase 5 do plano do Agent): o Python que o Agent instala na máquina.

Cada versão fica em ``<pasta>/<chave>/<versao>/`` (``runtime.zip`` + ``manifesto-assinado.json``), assinada no PC de
quem publica com a chave de conteúdo (``tools/publicacao/publicacao.py assinar-runtime``). O Portal só entrega a versão
que passa na cadeia inteira (raiz → declaração vigente → manifesto do tipo ``runtime`` com a mesma chave e versão da
pasta → pacote e cada arquivo); o Agent confere tudo de novo com a raiz dele. Qual versão uma automação usa vem do
pacote assinado dela (``.python-version``), nunca do Portal.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from modules.shared.infrastructure import confianca

NOME_DO_PACOTE = "runtime.zip"
NOME_DO_ENVELOPE = "manifesto-assinado.json"
# A conferência de uma pasta vale por 10 min (ou até um dos arquivos, a declaração ou a raiz mudarem).
VALIDADE_DA_CONFERENCIA = timedelta(minutes=10)
_CHAVE = re.compile(r"^[a-z][a-z0-9]*([._-][a-z0-9]+)*$")

_conferidas: dict[tuple[Any, ...], tuple["RuntimeNoProjeto", datetime]] = {}
_trava = threading.Lock()


class RuntimeNaoEncontrado(LookupError):
    pass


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
        texto, sequencia = self._declaracao()
        raiz = self._raiz()
        marca = (str(self.pasta), chave, versao, _assinatura_do_arquivo(envelope), _assinatura_do_arquivo(pacote),
                 hash(texto), sequencia, hash(raiz))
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
        return RuntimeNoProjeto(chave, versao, tamanho=verificado.pacote_tamanho)

    def abrir(self, chave: str, versao: str) -> tuple[bytes, Path]:
        """O envelope e o pacote de uma versão válida (o Agent confere tudo de novo)."""
        conferido = self.conferir(chave, versao)
        if not conferido.valido:
            raise RuntimeNaoEncontrado(f"{chave} {versao}: {conferido.recusa} ({conferido.detalhe})")
        pasta = self.pasta / chave / versao
        return (pasta / NOME_DO_ENVELOPE).read_bytes(), pasta / NOME_DO_PACOTE
