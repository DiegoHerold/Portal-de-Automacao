"""Transporte do Agent simulado: HTTPS e WebSocket ``wss``, sempre com a CA fixada.

Regras (``docs/agent/plano.md`` S4 e ``contracts/enrollment/v1/README.md``):

- Só ``https``/``wss``. O certificado do Portal é conferido contra **a CA informada e só ela** (o
  repositório de certificados do sistema não entra), com o nome do servidor conferido. Nada de
  ignorar erro de certificado.
- Nenhum redirecionamento é seguido sozinho. URL de outra origem é recusada
  (``UrlDeOutraOrigem``); a única exceção é o ``302`` do pacote para o armazenamento, tratado pelo
  ``AgentSimulado.baixar_pacote`` sem mandar a sessão.
- O WebSocket não usa compressão (como o ``ClientWebSocket`` do .NET) nem proxy do sistema; uma
  thread lê os quadros e entrega cada um, com a hora de chegada, a quem abriu a conexão.
"""

from __future__ import annotations

import json
import ssl
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import ClientConnection, connect

AGENTE_HTTP = "agent-simulado/1.0"


class UrlDeOutraOrigem(ValueError):
    """O Portal mandou o Agent para outra origem (só o 302 do pacote pode)."""


class ConexaoRecusada(Exception):
    """O WebSocket não abriu: resposta HTTP (401 sem sessão válida; 503 Portal indisponível) com o
    payload de um ``portal.error`` no corpo."""

    def __init__(self, status: int, corpo: Any) -> None:
        super().__init__(f"WebSocket recusado: HTTP {status} {corpo}")
        self.status = status
        self.corpo = corpo


def contexto_tls(arquivo_ca: str | Path) -> ssl.SSLContext:
    """TLS 1.2 ou mais, confiando só na CA informada, com o nome do servidor conferido."""
    contexto = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=str(arquivo_ca))
    contexto.minimum_version = ssl.TLSVersion.TLSv1_2
    contexto.check_hostname = True
    contexto.verify_mode = ssl.CERT_REQUIRED
    return contexto


class PortalHttps:
    """Cliente HTTPS do Agent para um Portal (uma origem só)."""

    def __init__(self, url: str, arquivo_ca: str | Path, *, ip_de_origem: str | None = None,
                 espera: float = 15.0) -> None:
        partes = urlsplit(url)
        if partes.scheme != "https" or not partes.netloc:
            raise ValueError(f"o Agent só fala HTTPS com o Portal: {url!r}")
        self.origem = f"https://{partes.netloc}"
        self.tls = contexto_tls(arquivo_ca)
        cabecalhos = {"User-Agent": AGENTE_HTTP}
        if ip_de_origem:
            # O nginx do Portal acrescenta o IP real da máquina. Os testes simulam máquinas diferentes
            # assim (o limite de pedidos de cadastro é por IP e no teste tudo vem de 127.0.0.1).
            cabecalhos["X-Forwarded-For"] = ip_de_origem
        self.cliente = httpx.Client(base_url=self.origem, verify=self.tls, follow_redirects=False, timeout=espera,
                                    headers=cabecalhos)

    @property
    def url_do_websocket(self) -> str:
        return "wss://" + self.origem.removeprefix("https://") + "/api/v1/agent-gateway/connect"

    def mesma_origem(self, url: str) -> bool:
        partes = urlsplit(urljoin(self.origem + "/", url))
        return f"{partes.scheme}://{partes.netloc}" == self.origem

    def url_do_portal(self, url: str) -> str:
        """URL que o Portal mandou (relativa ou absoluta), desde que seja do próprio Portal."""
        if not self.mesma_origem(url):
            raise UrlDeOutraOrigem(f"URL de outra origem recusada: {url}")
        return urljoin(self.origem + "/", url)

    def pedir(self, metodo: str, caminho: str, *, token: str | None = None, **kwargs: Any) -> httpx.Response:
        """Uma requisição ao Portal. ``token``: a sessão ``ast_…`` (só vai no cabeçalho, nunca na URL)."""
        url = self.url_do_portal(caminho)
        cabecalhos = dict(kwargs.pop("headers", None) or {})
        if token:
            cabecalhos["Authorization"] = f"Bearer {token}"
        return self.cliente.request(metodo, url, headers=cabecalhos, **kwargs)

    def baixar_do_armazenamento(self, url: str) -> httpx.Response:
        """O ``302`` do pacote: outra origem, sem a sessão. O arquivo só vale depois de conferido."""
        partes = urlsplit(url)
        if partes.scheme != "https":
            raise UrlDeOutraOrigem(f"armazenamento sem HTTPS: {url}")
        return self.cliente.get(url)  # o cliente não guarda a sessão: ela só vai quando pedir() recebe o token

    def fechar(self) -> None:
        self.cliente.close()


class ConexaoWebSocket:
    """Um WebSocket aberto com o Portal e a thread que lê os quadros."""

    def __init__(self, url: str, tls: ssl.SSLContext, token: str | None, *,
                 ao_receber: Callable[[str | bytes, float], None], max_quadro: int, espera: float = 15.0) -> None:
        self.url = url
        self.tls = tls
        self.token = token
        self.ao_receber = ao_receber
        self.max_quadro = max_quadro
        self.espera = espera
        self.ws: ClientConnection | None = None
        self.fechada = threading.Event()
        self.codigo: int | None = None
        self.motivo: str = ""
        self.fechada_em: float | None = None
        self._thread: threading.Thread | None = None

    def abrir(self) -> None:
        cabecalhos = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            self.ws = connect(self.url, ssl=self.tls, additional_headers=cabecalhos, compression=None, proxy=None,
                              open_timeout=self.espera, close_timeout=5, max_size=self.max_quadro,
                              user_agent_header=AGENTE_HTTP)
        except InvalidStatus as exc:
            resposta = exc.response
            try:
                corpo: Any = json.loads(resposta.body or b"null")
            except ValueError:
                corpo = (resposta.body or b"").decode("utf-8", "replace")
            raise ConexaoRecusada(resposta.status_code, corpo) from exc
        self._thread = threading.Thread(target=self._ler, name="agent-simulado-leitura", daemon=True)
        self._thread.start()

    def _ler(self) -> None:
        assert self.ws is not None
        try:
            while True:
                dado = self.ws.recv()
                self.ao_receber(dado, time.monotonic())
        except ConnectionClosed as exc:
            recebido = exc.rcvd
            self.codigo = recebido.code if recebido is not None else 1006
            self.motivo = recebido.reason if recebido is not None else ""
        except Exception as exc:  # noqa: BLE001 - qualquer outra falha também encerra a leitura
            self.codigo = 1006
            self.motivo = repr(exc)
        finally:
            self.fechada_em = time.monotonic()
            self.fechada.set()

    def enviar_texto(self, texto: str) -> None:
        assert self.ws is not None
        self.ws.send(texto)

    def enviar_bytes(self, dados: bytes) -> None:
        assert self.ws is not None
        self.ws.send(dados)

    def fechar(self, codigo: int = 1000) -> None:
        if self.ws is not None and not self.fechada.is_set():
            try:
                self.ws.close(code=codigo)
            except Exception:  # noqa: BLE001 - já fechada do outro lado
                pass
        if self._thread is not None:
            self._thread.join(timeout=self.espera)
