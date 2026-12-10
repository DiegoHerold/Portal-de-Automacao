"""Modo agente: a automação fala só com o Agent local, por um named pipe da tentativa.

O ExecutionHost cria o pipe e entrega nome e token em AUTOMATION_EVENTS_PIPE e
AUTOMATION_EVENTS_TOKEN. O protocolo (contracts/automation-events/v1/README.md) é de
pergunta e resposta: no Windows, leitura e escrita síncronas no mesmo handle se bloqueiam,
então o SDK nunca deixa uma leitura pendurada, e uma trava faz cada pergunta esperar a
resposta antes da próxima (os eventos saem numa thread; segredos, e-mail e imagens, noutra).

Desde a 0.7.0 o Agent também atende pedidos pelo pipe (``{"tipo": "pedido"}``): segredos e
e-mail, que ele pede ao Portal com a sessão dele e o escopo desta tentativa, e as imagens dos
passos, que ele guarda cifradas até enviar. Agent anterior (sem pedidos): a imagem vai como
arquivo na pasta de artefatos, e segredos e e-mail avisam que não estão disponíveis.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, BinaryIO

from .transporte import FalhaDeTransporte, Recusado

ESPERA_PIPE_OCUPADO_S = 5.0
ESPERA_RESPOSTA_S = 30.0  # Agent que não responde não pode travar a automação
ESPERA_DO_PEDIDO_S = 90.0  # o pedido vai ao Portal (o e-mail sai pelo Graph na hora)
LIMITE_LINHA = 64 * 1024 + 1024
# Status do Portal que são recusa definitiva (como no modo direto); o resto é falha de transporte.
RECUSAS = {400, 401, 403, 404, 409, 413, 415, 422}


def nome_de_artefato(nome: str) -> str:
    """O nome que o Portal aceita para o arquivo (contracts/messages/agent-to-portal/artifact-created: letras sem
    acento, números, ponto, hífen e sublinhado). Fora disso o Portal recusava o arquivo e ele não chegava:
    "lote 20261210-163031 resultado.csv" vira "lote_20261210-163031_resultado.csv"."""
    sem_acento = unicodedata.normalize("NFKD", Path(nome).name).encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"[^A-Za-z0-9_.-]+", "_", sem_acento)
    limpo = re.sub(r"_+(?=\.)", "", limpo).lstrip("._").rstrip("_") or "arquivo"
    return limpo[:200]


class TransporteAgente:
    nome = "agente"
    pedidos_pela_conexao = True  # segredos, e-mail e imagem vão pelo pipe dos eventos: ele precisa estar aberto

    def __init__(self, pipe: str, token: str, pasta_imagens: Path) -> None:
        if not pipe or not token:
            raise ValueError("modo agente sem AUTOMATION_EVENTS_PIPE ou AUTOMATION_EVENTS_TOKEN")
        self._caminho = pipe if pipe.startswith("\\\\.\\pipe\\") else f"\\\\.\\pipe\\{pipe}"
        self._token = token
        self._pasta_imagens = pasta_imagens
        self._arquivo: BinaryIO | None = None
        self._buffer = b""
        self._comandos: list[dict[str, Any]] = []
        self._trava = threading.RLock()
        self._sem_pedidos = False  # Agent anterior à etapa 3 da Fase 5

    # -- conexão -----------------------------------------------------------
    def conectar(self) -> int:
        with self._trava:
            return self._conectar()

    def _conectar(self) -> int:
        self.fechar()
        limite = time.monotonic() + ESPERA_PIPE_OCUPADO_S
        while True:
            try:
                self._arquivo = open(self._caminho, "r+b", buffering=0)  # noqa: SIM115 - vive enquanto a conexão
                break
            except OSError as exc:
                # 231 = ERROR_PIPE_BUSY: o ExecutionHost ainda está recriando o pipe.
                if getattr(exc, "winerror", None) == 231 and time.monotonic() < limite:
                    time.sleep(0.1)
                    continue
                raise FalhaDeTransporte(f"Agent local indisponível ({exc.__class__.__name__})") from exc
        self._buffer = b""
        self._escrever({"tipo": "ola", "token": self._token})
        resposta = self._ler_ate({"ok", "erro"})
        if resposta["tipo"] == "erro":
            self.fechar()
            raise Recusado(f"Agent recusou a conexão: {resposta.get('motivo')}")
        return int(resposta.get("ultima_sequencia") or 0)

    # -- pedidos (o Agent pede ao Portal, com o escopo desta tentativa) ----------
    def email(self, dados: dict[str, Any]) -> dict[str, Any]:
        return self._pedir("email", dados)

    def registrar_email(self, dados: dict[str, Any]) -> dict[str, Any]:
        return self._pedir("email_registro", dados)

    def segredos(self, chaves: list[str]) -> dict[str, Any]:
        """A resposta fica só na memória; o Agent guarda os valores ocultos para mascarar o que sair."""
        resposta = self._pedir("segredos", {"chaves": chaves})
        return {"segredos": dict(resposta.get("segredos") or {}), "negados": dict(resposta.get("negados") or {})}

    def _pedir(self, pedido: str, dados: dict[str, Any]) -> dict[str, Any]:
        if self._sem_pedidos:
            raise FalhaDeTransporte("o Agent desta máquina ainda não atende pedidos (atualize o Portal Biason)")
        identificador = uuid.uuid4().hex
        with self._trava:
            self._escrever({"tipo": "pedido", "id": identificador, "pedido": pedido, "dados": dados})
            try:
                resposta = self._ler_ate({"resposta"}, max(ESPERA_DO_PEDIDO_S, ESPERA_RESPOSTA_S))
            except Recusado as exc:
                if "tipo_desconhecido" in str(exc):
                    self._sem_pedidos = True
                    raise FalhaDeTransporte("o Agent desta máquina ainda não atende pedidos (atualize o Portal Biason)") from exc
                raise
        if resposta.get("id") != identificador:
            raise FalhaDeTransporte("resposta do Agent fora de ordem")
        status = int(resposta.get("status") or 0)
        corpo = resposta.get("corpo") if isinstance(resposta.get("corpo"), dict) else {}
        if 200 <= status < 300:
            return corpo
        motivo = str(corpo.get("erro") or f"status {status}")
        if status in RECUSAS:
            raise Recusado(f"Portal recusou ({status}): {motivo}", codigo=status)
        raise FalhaDeTransporte(f"Portal indisponível pelo Agent ({status}): {motivo}")

    def fechar(self) -> None:
        if self._arquivo is not None:
            try:
                self._arquivo.close()
            except OSError:
                pass
        self._arquivo = None

    # -- eventos e comandos -------------------------------------------------
    def enviar(self, eventos: list[dict[str, Any]]) -> int:
        confirmada = 0
        with self._trava:
            for evento in eventos:
                self._escrever({"tipo": "evento", "evento": evento})
                resposta = self._ler_ate({"ack", "erro"})
                if resposta["tipo"] == "erro":
                    raise Recusado(f"Agent recusou o evento {evento['sequence']}: {resposta.get('motivo')}")
                confirmada = max(confirmada, int(resposta["sequencia"]))
        return confirmada

    def comandos(self) -> list[dict[str, Any]]:
        with self._trava:
            self._escrever({"tipo": "ping"})
            self._ler_ate({"pong"})
            pendentes, self._comandos = self._comandos, []
        return pendentes

    def enviar_imagem(self, imagem_id: str, jpeg: bytes) -> None:
        """Pelo pipe: o Agent guarda cifrada e envia por HTTPS quando o passo chega (nada em claro no disco).
        Agent sem pedidos: a imagem fica na pasta de artefatos da tentativa, como antes."""
        if not self._sem_pedidos:
            try:
                self._pedir("imagem", {"imagem_id": imagem_id, "jpeg_base64": base64.b64encode(jpeg).decode("ascii")})
                return
            except FalhaDeTransporte:
                if not self._sem_pedidos:
                    raise
        self._pasta_imagens.mkdir(parents=True, exist_ok=True)
        temporario = self._pasta_imagens / f"{imagem_id}.jpg.tmp"
        temporario.write_bytes(jpeg)
        temporario.replace(self._pasta_imagens / f"{imagem_id}.jpg")

    def enviar_arquivo(self, caminho: Path, nome: str, item: str | None, tipo: str) -> None:
        """Copia para a pasta de artefatos da tentativa; o Agent recolhe e envia ao Portal.
        O nome fica no formato do contrato (sem espaço nem acento; ver ``nome_de_artefato``). Nome repetido ganha um
        número, para um arquivo não apagar o outro."""
        pasta = self._pasta_imagens.parent
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / nome_de_artefato(nome)
        base, extensao, n = destino.stem, destino.suffix, 2
        while destino.exists():
            destino = pasta / f"{base}-{n}{extensao}"
            n += 1
        temporario = destino.with_name(destino.name + ".tmp")
        shutil.copyfile(caminho, temporario)
        temporario.replace(destino)

    # -- linhas -------------------------------------------------------------
    def _escrever(self, mensagem: dict[str, Any]) -> None:
        if self._arquivo is None:
            raise FalhaDeTransporte("sem conexão com o Agent local")
        try:
            self._arquivo.write(json.dumps(mensagem, ensure_ascii=False).encode("utf-8") + b"\n")
        except OSError as exc:
            self.fechar()
            raise FalhaDeTransporte(f"conexão com o Agent caiu ({exc.__class__.__name__})") from exc

    def _ler_ate(self, tipos: set[str], espera: float | None = None) -> dict[str, Any]:
        """Lê até uma resposta de um dos ``tipos``, guardando os comandos que chegarem antes."""
        while True:
            mensagem = self._ler_linha(espera)
            if mensagem.get("tipo") == "comando" and isinstance(mensagem.get("comando"), dict):
                self._comandos.append(mensagem["comando"])
                continue
            if mensagem.get("tipo") in tipos:
                return mensagem
            if mensagem.get("tipo") == "erro":
                raise Recusado(f"Agent respondeu erro: {mensagem.get('motivo')}")

    def _esperar_dados(self, espera: float | None = None) -> None:
        """Leitura síncrona não tem tempo limite: espera os dados chegarem antes de ler."""
        assert self._arquivo is not None
        # Só existem no Windows, onde há o pipe do Agent: importados aqui, o SDK carrega em qualquer sistema
        # (no Linux, só o modo direto e o desligado; ver docs/automacao-no-linux.md).
        import _winapi
        import msvcrt

        handle = msvcrt.get_osfhandle(self._arquivo.fileno())
        espera = ESPERA_RESPOSTA_S if espera is None else espera
        limite = time.monotonic() + espera
        while True:
            try:
                disponiveis, _ = _winapi.PeekNamedPipe(handle, 0)
            except OSError as exc:
                self.fechar()
                raise FalhaDeTransporte(f"conexão com o Agent caiu ({exc.__class__.__name__})") from exc
            if disponiveis:
                return
            if time.monotonic() >= limite:
                self.fechar()
                raise FalhaDeTransporte(f"o Agent não respondeu em {espera:.0f}s")
            time.sleep(0.005)

    def _ler_linha(self, espera: float | None = None) -> dict[str, Any]:
        if self._arquivo is None:
            raise FalhaDeTransporte("sem conexão com o Agent local")
        while b"\n" not in self._buffer:
            self._esperar_dados(espera)
            try:
                bloco = self._arquivo.read(4096)
            except OSError as exc:
                self.fechar()
                raise FalhaDeTransporte(f"conexão com o Agent caiu ({exc.__class__.__name__})") from exc
            if not bloco:
                self.fechar()
                raise FalhaDeTransporte("o Agent fechou a conexão")
            self._buffer += bloco
            if len(self._buffer) > LIMITE_LINHA:
                self.fechar()
                raise FalhaDeTransporte("resposta do Agent acima do limite")
        linha, self._buffer = self._buffer.split(b"\n", 1)
        return json.loads(linha.decode("utf-8"))
