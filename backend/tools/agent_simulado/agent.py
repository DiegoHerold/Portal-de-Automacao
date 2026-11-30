"""O Agent simulado: o lado da máquina do protocolo Portal-Agent, de ponta a ponta.

Regras que o simulador cumpre (as mesmas que o Agent .NET vai cumprir):

- Cadastro com chave P-256 e código de conferência; sessão por desafio assinado; ``agent_instance_id``
  novo a cada conexão (e a sessão é aberta para aquela instância).
- Só ``wss``/``https`` com a CA fixada; nenhuma URL de outra origem, exceto o ``302`` do pacote.
- Todo comando recebe ``agent.command.ack``: ``received`` ao chegar (``rejected EXPIRED`` se já
  venceu). Comando repetido (mesmo ``command_id``) recebe o mesmo ack, sem ser entregue de novo.
- Não inicia sem ``execution.commit``; a primeira renovação do lease vem antes de iniciar.
- O pacote só vale com a publicação assinada (Fase 2): baixa o envelope e a declaração de chaves e
  confere a cadeia inteira com ``verificar_publicacao`` (raiz pinada, declaração, assinatura, piso,
  tamanho e SHA-256) antes de "executar"; guarda a maior sequência de declaração vista e o piso de
  cada chave, como o Agent .NET vai guardar.
- ``sent_at`` em UTC com ``Z``, corrigido pelo ``portal_time`` do ``agent.connected`` quando o relógio
  diverge.
- Tudo o que envia passa pelo contrato antes (fora dele: ``ContractViolation``); tudo o que recebe é
  conferido e o que não segue o contrato vai para ``violacoes``.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import httpx
from websockets.exceptions import ConnectionClosed

from modules.shared.infrastructure import confianca
from modules.shared.infrastructure.contracts import ContractViolation, validate_document
from tools.agent_simulado import contratos
from tools.agent_simulado.conexao import ConexaoRecusada, ConexaoWebSocket, PortalHttps, UrlDeOutraOrigem
from tools.agent_simulado.identidade import Identidade, mensagem_do_desafio, nova_instancia

BASE = "/api/v1/agent-gateway"
PROTOCOLO = "1.0"
# Relógio diferente do Portal por mais que isto: o sent_at passa a ser corrigido pelo portal_time.
TOLERANCIA_DO_RELOGIO = timedelta(seconds=5)


class RecusaHttp(Exception):
    """Uma rota HTTPS do Agent respondeu com recusa (o corpo não diz o motivo; a auditoria diz)."""

    def __init__(self, rota: str, resposta: httpx.Response) -> None:
        super().__init__(f"{rota}: HTTP {resposta.status_code} {resposta.text[:300]}")
        self.status = resposta.status_code
        self.resposta = resposta


class RecusaDoPortal(Exception):
    """O Portal respondeu à mensagem com ``portal.error``."""

    def __init__(self, erro: dict[str, Any]) -> None:
        payload = erro.get("payload") or {}
        super().__init__(f"portal.error {payload.get('code')}: {payload.get('message')}")
        self.erro = erro
        self.codigo = payload.get("code")


class SemCommit(RuntimeError):
    """Pediram ao Agent para começar (ou buscar a entrada) sem o ``execution.commit`` daquela tentativa."""


class SemAprovacao(RuntimeError):
    """A sessão não saiu: o cadastro está pendente, recusado, em quarentena ou revogado."""

    def __init__(self, sessao: dict[str, Any]) -> None:
        super().__init__(f"sessão sem token: {sessao.get('status')}")
        self.sessao = sessao


class PacoteAdulterado(RuntimeError):
    """O pacote baixado não confere com o SHA-256 e o tamanho da oferta."""


class PublicacaoRecusadaPeloAgent(RuntimeError):
    """A publicação do pacote não passou na cadeia (``contracts/release/v1``): ``codigo`` é o código fixo."""

    def __init__(self, codigo: str, detalhe: str) -> None:
        super().__init__(f"{codigo}: {detalhe}")
        self.codigo = codigo
        self.detalhe = detalhe


@dataclass(frozen=True)
class Recebida:
    """Uma mensagem do Portal, como chegou, e quando (``time.monotonic()``)."""

    mensagem: dict[str, Any]
    momento: float


@dataclass(frozen=True)
class Queda:
    """Como a conexão acabou: código de fechamento e o ``portal.disconnect`` que veio antes, se veio."""

    codigo: int | None
    desconexao: dict[str, Any] | None
    momento: float | None


def agora_utc() -> datetime:
    return datetime.now(UTC)


def texto_utc(quando: datetime) -> str:
    """RFC 3339 em UTC com ``Z`` (milissegundos)."""
    return quando.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _payload(mensagem: dict[str, Any]) -> dict[str, Any]:
    """Aceita o envelope inteiro ou só o payload."""
    if "message_type" in mensagem and isinstance(mensagem.get("payload"), dict):
        return mensagem["payload"]
    return mensagem


class AgentSimulado:
    """Uma máquina com o Agent, falando com um Portal de verdade.

    Uso típico::

        ag = AgentSimulado("https://127.0.0.1:8443", "ca.pem")
        ag.cadastrar()                 # pendente; o administrador confere ag.identidade.codigo
        ag.aguardar_aprovacao()
        ag.conectar()                  # sessão nova, instância nova, agent.connect -> agent.connected
        ag.heartbeat()
        oferta = ag.receber("execution.offer")
        commit = ag.aceitar(oferta)
        entrada = ag.buscar_entrada(commit)
        pacote = ag.baixar_pacote(commit)
        ag.iniciar(commit)             # renova o lease antes, se ainda não renovou
        ag.eventos(commit, eventos_da_automacao)
        ag.enviar_print(commit, "img_1", jpeg)
        ag.concluir(commit, "ok")
        assert ag.violacoes == []
    """

    def __init__(self, portal_url: str, arquivo_ca: str | Path, *, nome_maquina: str | None = None,
                 hostname: str | None = None, tem_tpm: bool = True, versao: str = "0.1.0",
                 identidade: Identidade | None = None, ip_de_origem: str | None = None,
                 confirmar_comandos: bool = True, espera: float = 15.0, raiz: str | None = None) -> None:
        self.portal = PortalHttps(portal_url, arquivo_ca, ip_de_origem=ip_de_origem, espera=espera)
        self.identidade = identidade or Identidade()
        self.nome_maquina = nome_maquina or f"SIM-{uuid.uuid4().hex[:8].upper()}"
        self.hostname = hostname or self.nome_maquina.lower()
        self.tem_tpm = tem_tpm
        self.versao = versao
        self.installation_id = str(uuid.uuid4())
        self.confirmar_comandos = confirmar_comandos
        self.espera = espera
        self.iniciado_em = agora_utc()

        self.pedido: dict[str, Any] | None = None
        self.agent_id: str | None = None
        self.sessao: dict[str, Any] | None = None
        self.token: str | None = None
        self.agent_instance_id: str | None = None
        self.conectado: dict[str, Any] | None = None
        self.desconexao: dict[str, Any] | None = None

        self.violacoes: list[str] = []
        self.recebidas: list[Recebida] = []

        # Confiança das publicações: a raiz pinada (a do repositório, ou a de teste) e o que já foi visto.
        self.raiz = raiz if raiz is not None else confianca.carregar_raiz()
        self.sequencia_vista = 0
        self.pisos: dict[str, str] = {}

        self._condicao = threading.Condition()
        self._caixa: list[dict[str, Any]] = []
        self._respostas: dict[str, list[dict[str, Any]]] = {}
        self._acks_de_comando: dict[str, dict[str, Any] | None] = {}
        self._ofertas: dict[str, dict[str, Any]] = {}
        self._commits: dict[str, dict[str, Any]] = {}
        self._sequencias: dict[str, int] = {}
        self._renovacoes: dict[str, int] = {}
        self._rodando: set[str] = set()
        self._diferenca_do_relogio = timedelta()
        self._ws: ConexaoWebSocket | None = None

    # ------------------------------------------------------------------ ciclo de vida

    def __enter__(self) -> "AgentSimulado":
        return self

    def __exit__(self, *_: Any) -> None:
        self.fechar()

    def fechar(self) -> None:
        self.desconectar()
        self.portal.fechar()

    @property
    def codigo(self) -> str:
        """Código de conferência que a máquina mostra ao administrador."""
        return self.identidade.codigo

    # ------------------------------------------------------------------ HTTPS sem sessão

    def cadastrar(self) -> dict[str, Any]:
        """``POST /enrollment``: pedido pendente. Mesma chave com pedido pendente devolve o mesmo pedido."""
        corpo = {"machine_name": self.nome_maquina, "hostname": self.hostname, "public_key": self.identidade.pem_publica,
                 "agent_version": self.versao, "has_tpm": self.tem_tpm, "installation_id": self.installation_id,
                 "verification_code": self.identidade.codigo}
        self._conferir_pedido("enrollment/v1/enrollment-request.schema.json", corpo)
        resposta = self.portal.pedir("POST", f"{BASE}/enrollment", json=corpo)
        if resposta.status_code not in (200, 201):
            raise RecusaHttp("enrollment", resposta)
        pedido = self._documento(contratos.ENROLLMENT_RESPONSE, resposta, "enrollment")
        if pedido.get("verification_code") != self.identidade.codigo:
            self.violacoes.append(f"enrollment: código {pedido.get('verification_code')} diferente do da máquina")
        self.pedido = pedido
        self.agent_id = pedido["agent_id"]
        return pedido

    def abrir_sessao(self, instancia: str | None = None) -> dict[str, Any]:
        """Desafio assinado → sessão. Só ``approved`` traz token; os outros estados vêm sem."""
        if self.agent_id is None:
            raise RuntimeError("cadastre a máquina antes de abrir a sessão")
        instancia = instancia or self.agent_instance_id or nova_instancia()
        pedido_desafio = {"agent_id": self.agent_id, "agent_instance_id": instancia}
        self._conferir_pedido("enrollment/v1/challenge-request.schema.json", pedido_desafio)
        resposta = self.portal.pedir("POST", f"{BASE}/session/challenge", json=pedido_desafio)
        if resposta.status_code != 200:
            raise RecusaHttp("session/challenge", resposta)
        desafio = self._documento(contratos.CHALLENGE, resposta, "session/challenge")
        mensagem = mensagem_do_desafio(self.agent_id, instancia, desafio["challenge_id"], desafio["nonce"])
        pedido_sessao = {"agent_id": self.agent_id, "agent_instance_id": instancia,
                         "challenge_id": desafio["challenge_id"], "signature": self.identidade.assinar(mensagem)}
        self._conferir_pedido("enrollment/v1/session-request.schema.json", pedido_sessao)
        resposta = self.portal.pedir("POST", f"{BASE}/session", json=pedido_sessao)
        if resposta.status_code != 200:
            raise RecusaHttp("session", resposta)
        sessao = self._documento(contratos.SESSION, resposta, "session")
        self.sessao = sessao
        if sessao.get("status") == "approved":
            self.token = sessao["token"]
            self.agent_instance_id = instancia
        return sessao

    def aguardar_aprovacao(self, timeout: float = 30.0) -> dict[str, Any]:
        """Tenta a sessão com espera crescente até sair o token. Recusado, quarentena ou revogado:
        para de tentar (``SemAprovacao``)."""
        instancia = nova_instancia()
        limite = time.monotonic() + timeout
        intervalo = 0.2
        while True:
            sessao = self.abrir_sessao(instancia)
            if sessao["status"] == "approved":
                return sessao
            if sessao["status"] != "pending" or time.monotonic() + intervalo > limite:
                raise SemAprovacao(sessao)
            time.sleep(intervalo)
            intervalo = min(intervalo * 2, 2.0)

    # ------------------------------------------------------------------ WebSocket

    def abrir_websocket(self, token: str | None = None) -> None:
        """Só abre o WebSocket (sem o ``agent.connect``). Sem sessão válida: ``ConexaoRecusada`` com o
        payload do ``portal.error`` (conferido contra o contrato)."""
        self.desconectar()
        with self._condicao:
            self._caixa.clear()
            self._respostas.clear()
            self._acks_de_comando.clear()
            self.desconexao = None
            self.conectado = None
        limite = contratos.limites()["websocket"]["max_frame_bytes"]
        conexao = ConexaoWebSocket(self.portal.url_do_websocket, self.portal.tls, token if token is not None else self.token,
                                   ao_receber=self._ao_receber, max_quadro=limite, espera=self.espera)
        self._ws = conexao  # antes de abrir: a thread de leitura já pode precisar responder
        try:
            conexao.abrir()
        except ConexaoRecusada as exc:
            self._ws = None
            violacao = contratos.conferir_documento(contratos.PORTAL_ERROR, exc.corpo, origem=f"recusa HTTP {exc.status}")
            if violacao:
                self.violacoes.append(violacao)
            raise
        except Exception:
            self._ws = None
            raise

    def conectar(self, *, versoes: tuple[str, ...] = (PROTOCOLO,), **handshake: Any) -> dict[str, Any]:
        """Instância nova, sessão nova para ela, WebSocket e ``agent.connect``. Devolve o
        ``agent.connected``. ``handshake``: campos do payload do ``agent.connect`` a trocar."""
        sessao = self.abrir_sessao(nova_instancia())
        if sessao["status"] != "approved":
            raise SemAprovacao(sessao)
        self.abrir_websocket()
        payload = {"agent_version": self.versao, "supported_protocol_versions": list(versoes),
                   "started_at": texto_utc(self.iniciado_em), "machine_name": self.nome_maquina,
                   "hostname": self.hostname, **handshake}
        connect = self.enviar("agent.connect", payload)
        resposta = self.resposta(connect)
        if resposta["message_type"] != "agent.connected":
            raise RecusaDoPortal(resposta)
        self.conectado = resposta["payload"]
        portal = datetime.fromisoformat(self.conectado["portal_time"].replace("Z", "+00:00"))
        diferenca = portal - agora_utc()
        self._diferenca_do_relogio = diferenca if abs(diferenca) > TOLERANCIA_DO_RELOGIO else timedelta()
        return resposta

    def desconectar(self, codigo: int = 1000) -> None:
        if self._ws is not None:
            self._ws.fechar(codigo)
            self._ws = None

    def envelope(self, message_type: str, payload: dict[str, Any], *, message_id: str | None = None,
                 sent_at: str | None = None, **campos: Any) -> dict[str, Any]:
        return {"protocol_version": PROTOCOLO, "message_id": message_id or f"msg_{uuid.uuid4().hex}",
                "message_type": message_type, "sent_at": sent_at or self.agora(), "agent_id": self.agent_id,
                "agent_instance_id": self.agent_instance_id, "payload": payload, **campos}

    def enviar(self, message_type: str, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        """Monta o envelope, confere contra o contrato (fora dele: ``ContractViolation``) e envia."""
        return self.enviar_envelope(self.envelope(message_type, payload, **kwargs))

    def enviar_envelope(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """Envia um envelope já montado (ex.: um exemplo de ``contracts/examples``), conferido antes."""
        contratos.conferir_envio(envelope)
        self._ws_aberto().enviar_texto(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")))
        return envelope

    def reenviar(self, envelope: dict[str, Any]) -> dict[str, Any]:
        """A mesma mensagem de novo (mesmo ``message_id`` e conteúdo; ``sent_at`` novo), como a fila
        local do Agent faz até o ``portal.ack``."""
        return self.enviar_envelope({**envelope, "sent_at": self.agora()})

    def enviar_cru(self, dado: str | bytes | dict[str, Any]) -> bool:
        """Envia sem conferir nada (para os testes de robustez do Portal). O Portal pode fechar a
        conexão no meio do envio (quadro grande demais): aí devolve ``False`` e ``esperar_queda`` diz
        o código."""
        conexao = self._ws_aberto()
        try:
            if isinstance(dado, bytes):
                conexao.enviar_bytes(dado)
            elif isinstance(dado, str):
                conexao.enviar_texto(dado)
            else:
                conexao.enviar_texto(json.dumps(dado, ensure_ascii=False, separators=(",", ":")))
        except ConnectionClosed:
            return False
        return True

    def resposta(self, enviada: dict[str, Any] | str, timeout: float | None = None) -> dict[str, Any]:
        """O ``portal.ack``/``portal.error`` (ou o ``agent.connected``) com ``correlation_id`` igual ao
        ``message_id`` da mensagem enviada."""
        message_id = enviada if isinstance(enviada, str) else enviada["message_id"]
        return self._esperar(lambda: self._tirar_resposta(message_id), timeout, f"resposta de {message_id}")

    def pedir(self, message_type: str, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        """Envia e espera o ``portal.ack`` (devolve o payload dele); ``portal.error`` levanta ``RecusaDoPortal``."""
        envelope = self.enviar(message_type, payload, **kwargs)
        resposta = self.resposta(envelope)
        if resposta["message_type"] != "portal.ack":
            raise RecusaDoPortal(resposta)
        ack = resposta["payload"]
        if ack.get("message_id") != envelope["message_id"] or ack.get("message_type") != message_type:
            self.violacoes.append(f"portal.ack de {message_type} aponta para outra mensagem: {ack}")
        return ack

    def receber(self, message_type: str, timeout: float | None = None,
                quando: Callable[[dict[str, Any]], bool] | None = None) -> dict[str, Any]:
        """A próxima mensagem do Portal deste tipo (comando novo, ``portal.disconnect``, ``portal.error``
        sem correlação), em envelope. ``quando``: condição sobre o payload."""

        def tirar() -> dict[str, Any] | None:
            for indice, mensagem in enumerate(self._caixa):
                if mensagem.get("message_type") == message_type and (quando is None or quando(mensagem.get("payload") or {})):
                    return self._caixa.pop(indice)
            return None

        return self._esperar(tirar, timeout, message_type)

    def esperar_queda(self, timeout: float | None = None) -> Queda:
        """Espera o Portal fechar a conexão. Devolve o código e o ``portal.disconnect`` que veio antes."""
        conexao = self._ws
        if conexao is None:
            raise RuntimeError("nenhuma conexão aberta")
        if not conexao.fechada.wait(timeout if timeout is not None else self.espera):
            raise TimeoutError(f"a conexão não caiu em {timeout or self.espera}s")
        return Queda(conexao.codigo, self.desconexao, conexao.fechada_em)

    def confirmar(self, comando: dict[str, Any], status: str = "received", *, reason_code: str | None = None,
                  result: dict[str, Any] | None = None) -> dict[str, Any]:
        """``agent.command.ack`` de um comando (o automático manda ``received``). Devolve o envelope."""
        bloco = comando["command"]
        payload: dict[str, Any] = {"command_id": bloco["command_id"], "command_sequence": bloco["command_sequence"],
                                   "status": status}
        if reason_code:
            payload["reason_code"] = reason_code
        if result is not None:
            payload["result"] = result
        ack = self.enviar("agent.command.ack", payload)
        with self._condicao:
            self._acks_de_comando[bloco["command_id"]] = ack
        return ack

    # ------------------------------------------------------------------ presença

    def heartbeat(self, **mudar: Any) -> dict[str, Any]:
        """Sinal de vida com a sessão de tela livre e as tentativas que estão rodando."""
        rodando = sorted(self._rodando)
        payload = {"observed_at": self.agora(), "agent_version": self.versao, "health": "healthy",
                   "uptime_seconds": int((agora_utc() - self.iniciado_em).total_seconds()),
                   "resources": {"cpu_usage_percentage": 7.5, "memory_total_mb": 16384, "memory_available_mb": 9000,
                                 "disk_free_mb": 120000},
                   "interactive_session": {"available": True, "locked": False, "session_type": "console"},
                   "pools": {"interactive": {"recommended_total": 1, "used": 0, "reserved": 0},
                             "browser": {"recommended_total": 1, "used": 0, "reserved": 0},
                             "background": {"recommended_total": 2, "used": 0, "reserved": 0}},
                   "running_attempts": rodando, "desired_state_revision_applied": 0, **mudar}
        return self.pedir("agent.heartbeat", payload)

    def capacidades(self, capacidades: list[dict[str, Any]] | None = None, revisao: int = 1) -> dict[str, Any]:
        """``agent.capabilities.updated`` com a lista inteira."""
        agora = self.agora()
        lista = capacidades if capacidades is not None else [
            {"key": "windows.desktop", "status": "available", "observed_at": agora},
            {"key": "agent.background_execution", "status": "available", "observed_at": agora},
        ]
        return self.pedir("agent.capabilities.updated", {"revision": revisao, "capabilities": lista})

    # ------------------------------------------------------------------ execução

    def aceitar(self, oferta: dict[str, Any], *, reserved_pools: dict[str, int] | None = None) -> dict[str, Any]:
        """``execution.accepted`` e espera o ``execution.commit`` daquela tentativa (devolve o payload)."""
        corpo = self._oferta(oferta)
        tentativa = corpo["execution_attempt_id"]
        payload: dict[str, Any] = {"execution_offer_id": corpo["execution_offer_id"], "execution_attempt_id": tentativa,
                                   "accepted_at": self.agora()}
        if reserved_pools:
            payload["reserved_pools"] = reserved_pools
        self.pedir("execution.accepted", payload)
        commit = self.receber("execution.commit", quando=lambda p: p.get("execution_attempt_id") == tentativa)
        return commit["payload"]

    def recusar(self, oferta: dict[str, Any], codigo: str, detalhes: dict[str, Any] | None = None) -> dict[str, Any]:
        """``execution.rejected``. Recusa não é falha da automação: o job volta para a fila."""
        corpo = self._oferta(oferta)
        payload: dict[str, Any] = {"execution_offer_id": corpo["execution_offer_id"],
                                   "execution_attempt_id": corpo["execution_attempt_id"],
                                   "task_execution_id": corpo["task_execution_id"], "rejection_code": codigo,
                                   "rejected_at": self.agora()}
        if detalhes:
            payload["rejection_details"] = detalhes
        return self.pedir("execution.rejected", payload)

    def buscar_entrada(self, commit: dict[str, Any]) -> dict[str, Any]:
        """``GET /attempts/{id}/input``: parâmetros e itens (a mesma montagem do modo direto). Só depois do commit."""
        tentativa = self._commit(commit)["execution_attempt_id"]
        resposta = self.portal.pedir("GET", f"{BASE}/attempts/{tentativa}/input", token=self.token)
        if resposta.status_code != 200:
            raise RecusaHttp("attempts/input", resposta)
        return self._documento(contratos.ATTEMPT_INPUT, resposta, "attempts/input")

    def baixar_pacote(self, oferta_ou_commit: dict[str, Any]) -> bytes:
        """O envelope assinado (``/attempts/{id}/package/manifesto``), a declaração de chaves vigente
        (``/confianca/declaracao``) e o pacote (``/attempts/{id}/package``), com a sessão. O pacote só
        vale se o SHA-256 e o tamanho conferirem com a oferta e se a publicação passar na cadeia inteira
        (``verificar_publicacao`` contra a raiz pinada, a sequência já vista e o piso da chave).
        ``302`` (armazenamento S3): segue sem a sessão e confere do mesmo jeito."""
        corpo = _payload(oferta_ou_commit)
        oferta = self._ofertas.get(corpo["execution_attempt_id"])
        if oferta is None:
            raise RuntimeError("pacote de uma tentativa que não foi oferecida a este Agent")
        tentativa = oferta["execution_attempt_id"]
        envelope = self.portal.pedir("GET", f"{BASE}/attempts/{tentativa}/package/manifesto", token=self.token)
        if envelope.status_code != 200:
            raise RecusaHttp("attempts/package/manifesto", envelope)
        declaracao = self.portal.pedir("GET", f"{BASE}/confianca/declaracao", token=self.token)
        if declaracao.status_code != 200:
            raise RecusaHttp("confianca/declaracao", declaracao)
        resposta = self.portal.pedir("GET", f"{BASE}/attempts/{tentativa}/package", token=self.token)
        if resposta.status_code == 302:
            resposta = self.portal.baixar_do_armazenamento(resposta.headers["location"])
        if resposta.status_code != 200:
            raise RecusaHttp("attempts/package", resposta)
        conteudo = resposta.content
        esperado = oferta["package"]
        if len(conteudo) != esperado["size_bytes"] or hashlib.sha256(conteudo).hexdigest() != esperado["sha256"]:
            raise PacoteAdulterado(f"pacote {esperado['id']} não confere com a oferta")
        chave = self._chave_do_piso(envelope.content)
        try:
            manifesto = confianca.verificar_publicacao(
                envelope.content, conteudo, declaracao=declaracao.content, raiz=self.raiz,
                sequencia_vista=self.sequencia_vista, piso=self.pisos.get(chave))
        except confianca.PublicacaoRecusada as exc:
            raise PublicacaoRecusadaPeloAgent(exc.codigo.value, exc.detalhe) from None
        if manifesto.pacote_sha256 != esperado["sha256"]:
            raise PacoteAdulterado(f"o manifesto assinado é de outro pacote que não o da oferta {esperado['id']}")
        lida = confianca.ler_json(declaracao.content, limite=confianca.LIMITE_DECLARACAO)
        self.sequencia_vista = max(self.sequencia_vista, int(lida["declaracao"]["sequencia"]))
        piso = self.pisos.get(chave)
        if piso is None or confianca.comparar_versoes(manifesto.versao_minima, piso) > 0:
            self.pisos[chave] = manifesto.versao_minima
        return conteudo

    @staticmethod
    def _chave_do_piso(envelope: bytes) -> str:
        """``tipo:chave`` do manifesto, para achar o piso já guardado (só leitura, antes de verificar)."""
        try:
            manifesto = confianca.ler_json(envelope)["manifesto"]
            return f"{manifesto['tipo']}:{manifesto['chave']}"
        except (confianca.PublicacaoRecusada, KeyError, TypeError):
            return ""

    def renovar_lease(self, commit: dict[str, Any], *, running: bool = False) -> dict[str, Any]:
        """``execution.lease.renew``; devolve o ``result`` do ack (lease, status, validade, sequência)."""
        corpo = self._commit(commit)
        tentativa = corpo["execution_attempt_id"]
        sequencia = self._renovacoes.get(tentativa, 0) + 1
        ack = self.pedir("execution.lease.renew", {"execution_attempt_id": tentativa, "lease_id": corpo["lease_id"],
                                                   "renewal_sequence": sequencia, "running": running,
                                                   "observed_at": self.agora()})
        self._renovacoes[tentativa] = sequencia
        return ack["result"]

    def iniciar(self, commit: dict[str, Any]) -> dict[str, Any]:
        """``execution.started``. Sem commit: ``SemCommit``. Sem renovação do lease ainda: renova antes
        (se a primeira renovação falhar, não inicia)."""
        corpo = self._commit(commit)
        tentativa = corpo["execution_attempt_id"]
        if tentativa not in self._renovacoes:
            self.renovar_lease(corpo, running=False)
        ack = self.pedir("execution.started", {"execution_offer_id": corpo["execution_offer_id"],
                                               "execution_attempt_id": tentativa, "started_at": self.agora()})
        self._rodando.add(tentativa)
        return ack

    def eventos(self, commit: dict[str, Any], eventos_da_automacao: list[dict[str, Any]]) -> dict[str, Any]:
        """``execution.event.batch`` com os eventos da automação (``automation-events/v1``) sem
        alteração, cada um como ``automation.event``; a numeração continua a da tentativa."""
        tentativa = self._commit(commit)["execution_attempt_id"]
        inicio = self._sequencias.get(tentativa, 0)
        lote = [{"event_id": f"evt_{uuid.uuid4().hex}", "event_sequence": inicio + n, "event_type": "automation.event",
                 "occurred_at": evento["occurred_at"], "payload": evento}
                for n, evento in enumerate(eventos_da_automacao, start=1)]
        ack = self.pedir("execution.event.batch", {"execution_attempt_id": tentativa, "events": lote})
        self._sequencias[tentativa] = inicio + len(lote)
        return ack["result"]

    def abrir_upload(self, commit: dict[str, Any], nome: str, conteudo: bytes,
                     content_type: str = "application/octet-stream") -> dict[str, Any]:
        """``artifact.created``; devolve o ``result`` do ack (artefato, ``upload_url``, sessão de upload).
        ``upload_url`` de outra origem: ``UrlDeOutraOrigem``."""
        tentativa = self._commit(commit)["execution_attempt_id"]
        ack = self.pedir("artifact.created", {"execution_attempt_id": tentativa, "name": nome,
                                              "content_type": content_type, "size_bytes": len(conteudo),
                                              "sha256": hashlib.sha256(conteudo).hexdigest()})
        resultado = ack["result"]
        self.portal.url_do_portal(resultado["upload_url"])  # outra origem: recusa antes de mandar qualquer byte
        return resultado

    def subir(self, upload: dict[str, Any], conteudo: bytes, content_type: str = "application/octet-stream",
              token: str | None = None) -> httpx.Response:
        """``PUT upload_url`` com a sessão (a desta conexão, ou ``token``)."""
        return self.portal.pedir("PUT", upload["upload_url"], token=token if token is not None else self.token,
                                 content=conteudo, headers={"Content-Type": content_type})

    def upload_concluido(self, commit: dict[str, Any], upload: dict[str, Any], conteudo: bytes) -> dict[str, Any]:
        """``artifact.uploaded`` depois do PUT."""
        tentativa = self._commit(commit)["execution_attempt_id"]
        return self.pedir("artifact.uploaded", {"artifact_id": upload["artifact"]["id"], "execution_attempt_id": tentativa,
                                                "upload_session_id": upload["upload_session_id"],
                                                "size_bytes": len(conteudo), "sha256": hashlib.sha256(conteudo).hexdigest()})

    def enviar_print(self, commit: dict[str, Any], imagem_id: str, jpeg: bytes) -> dict[str, Any]:
        """Imagem de um passo: ``artifact.created`` (``passos/<imagem_id>.jpg``) → PUT → ``artifact.uploaded``."""
        upload = self.abrir_upload(commit, f"passos/{imagem_id}.jpg", jpeg, "image/jpeg")
        resposta = self.subir(upload, jpeg, "image/jpeg")
        if resposta.status_code != 200:
            raise RecusaHttp("uploads", resposta)
        self.upload_concluido(commit, upload, jpeg)
        return upload

    def concluir(self, commit: dict[str, Any], situacao: str | None = "ok", *, resumo: str | None = None,
                 tipo: str = "execution.completed", erro: dict[str, Any] | None = None,
                 exit_code: int | None = 0) -> dict[str, Any]:
        """Fim da tentativa (``execution.completed|failed|cancelled|timed_out``). A situação que a
        automação declarou vai em ``result.situacao``; a numeração continua a dos eventos."""
        tentativa = self._commit(commit)["execution_attempt_id"]
        sequencia = self._sequencias.get(tentativa, 0) + 1
        payload: dict[str, Any] = {"execution_attempt_id": tentativa, "event_id": f"evt_{uuid.uuid4().hex}",
                                   "event_sequence": sequencia, "occurred_at": self.agora()}
        if exit_code is not None:
            payload["exit_code"] = exit_code
        if situacao or resumo:
            payload["result"] = {k: v for k, v in (("situacao", situacao), ("resumo", resumo)) if v}
        if erro:
            payload["error"] = erro
        ack = self.pedir(tipo, payload)
        self._sequencias[tentativa] = sequencia
        self._rodando.discard(tentativa)
        return ack

    # ------------------------------------------------------------------ apoio

    def agora(self) -> str:
        """``sent_at``/``observed_at``: UTC com ``Z``, no relógio do Portal."""
        return texto_utc(agora_utc() + self._diferenca_do_relogio)

    def http(self, metodo: str, caminho: str, *, token: str | None = None, **kwargs: Any) -> httpx.Response:
        """Requisição crua ao Portal (para os testes conferirem recusas)."""
        return self.portal.pedir(metodo, caminho, token=token, **kwargs)

    def mensagens(self, message_type: str) -> list[Recebida]:
        """Tudo o que chegou deste tipo, inclusive repetições (com a hora de chegada)."""
        with self._condicao:
            return [r for r in self.recebidas if r.mensagem.get("message_type") == message_type]

    def _ws_aberto(self) -> ConexaoWebSocket:
        if self._ws is None:
            raise RuntimeError("nenhuma conexão aberta")
        return self._ws

    def _oferta(self, oferta: dict[str, Any]) -> dict[str, Any]:
        corpo = _payload(oferta)
        conhecida = self._ofertas.get(corpo.get("execution_attempt_id"))
        if conhecida is None or conhecida.get("execution_offer_id") != corpo.get("execution_offer_id"):
            raise RuntimeError("oferta que o Portal não mandou para esta conexão")
        return conhecida

    def _commit(self, commit: dict[str, Any]) -> dict[str, Any]:
        corpo = _payload(commit)
        recebido = self._commits.get(corpo.get("execution_attempt_id"))
        if recebido is None or recebido.get("lease_id") != corpo.get("lease_id"):
            raise SemCommit(f"sem execution.commit da tentativa {corpo.get('execution_attempt_id')}")
        return recebido

    def _esperar(self, tirar: Callable[[], Any], timeout: float | None, o_que: str) -> Any:
        limite = time.monotonic() + (timeout if timeout is not None else self.espera)
        with self._condicao:
            while True:
                achado = tirar()
                if achado is not None:
                    return achado
                restante = limite - time.monotonic()
                fechada = self._ws is None or self._ws.fechada.is_set()
                if restante <= 0 or fechada:
                    situacao = "a conexão caiu" if fechada else f"nada em {timeout or self.espera}s"
                    raise TimeoutError(f"{o_que} não chegou ({situacao})")
                self._condicao.wait(min(restante, 0.2))

    def _tirar_resposta(self, message_id: str) -> dict[str, Any] | None:
        fila = self._respostas.get(message_id)
        if fila:
            return fila.pop(0)
        return None

    def _conferir_pedido(self, schema: str, documento: dict[str, Any]) -> None:
        erro = validate_document(schema, documento)
        if erro is not None:
            raise ContractViolation(erro)

    def _documento(self, schema: str, resposta: httpx.Response, origem: str) -> dict[str, Any]:
        try:
            documento = resposta.json()
        except ValueError:
            self.violacoes.append(f"{origem}: resposta sem JSON")
            raise
        violacao = contratos.conferir_documento(schema, documento, origem=origem)
        if violacao:
            self.violacoes.append(violacao)
        return documento

    # ------------------------------------------------------------------ leitura (thread da conexão)

    def _ao_receber(self, dado: str | bytes, momento: float) -> None:
        if isinstance(dado, bytes):
            self.violacoes.append("o Portal mandou um quadro binário")
            return
        try:
            corpo = json.loads(dado)
        except ValueError:
            self.violacoes.append(f"o Portal mandou um quadro que não é JSON: {dado[:200]!r}")
            return
        violacao = contratos.conferir_recebida(corpo, tamanho=len(dado.encode("utf-8")))
        if violacao:
            self.violacoes.append(violacao)
        if not isinstance(corpo, dict):
            return
        if (corpo.get("agent_id"), corpo.get("agent_instance_id")) != (self.agent_id, self.agent_instance_id):
            self.violacoes.append(f"{corpo.get('message_type')}: identidade diferente da sessão")
        tipo = corpo.get("message_type")
        if contratos.classe(tipo) == "comando":
            self._comando(corpo, momento)
            return
        with self._condicao:
            self.recebidas.append(Recebida(corpo, momento))
            correlacao = corpo.get("correlation_id")
            if tipo in ("portal.ack", "portal.error", "agent.connected") and correlacao:
                self._respostas.setdefault(correlacao, []).append(corpo)
            else:
                if tipo == "portal.disconnect":
                    self.desconexao = corpo.get("payload")
                self._caixa.append(corpo)
            self._condicao.notify_all()

    def _comando(self, corpo: dict[str, Any], momento: float) -> None:
        """Comando do Portal: ack (fora da trava) e entrega ao teste só da primeira vez. Só a thread de
        leitura passa por aqui, então um quadro é tratado inteiro antes do seguinte."""
        bloco = corpo.get("command") or {}
        command_id = bloco.get("command_id")
        with self._condicao:
            self.recebidas.append(Recebida(corpo, momento))
            repetido = command_id in self._acks_de_comando
            ack_anterior = self._acks_de_comando.get(command_id)
        if repetido:
            if ack_anterior is not None:
                self._mandar(ack_anterior, de_novo=True)  # repetido: o mesmo ack, sem executar de novo
            return
        try:
            vencido = datetime.fromisoformat(str(bloco.get("expires_at")).replace("Z", "+00:00")) <= agora_utc()
        except ValueError:
            vencido = False
        ack = None
        if vencido or self.confirmar_comandos:
            payload: dict[str, Any] = {"command_id": command_id, "command_sequence": bloco.get("command_sequence"),
                                       "status": "rejected" if vencido else "received"}
            if vencido:
                payload["reason_code"] = "EXPIRED"
            ack = self._mandar(self.envelope("agent.command.ack", payload))
        with self._condicao:
            self._acks_de_comando[command_id] = ack
            if not vencido:
                payload_do_comando = corpo.get("payload") or {}
                tentativa = payload_do_comando.get("execution_attempt_id")
                if corpo.get("message_type") == "execution.offer" and tentativa:
                    self._ofertas[tentativa] = payload_do_comando
                elif corpo.get("message_type") == "execution.commit" and tentativa:
                    self._commits[tentativa] = payload_do_comando
                self._caixa.append(corpo)
            self._condicao.notify_all()

    def _mandar(self, envelope: dict[str, Any], *, de_novo: bool = False) -> dict[str, Any] | None:
        """Envio da thread de leitura (o ack de comando). Fora do contrato vira violação; conexão
        caindo não é erro (o Portal reenvia o comando na próxima)."""
        try:
            return self.reenviar(envelope) if de_novo else self.enviar_envelope(envelope)
        except ContractViolation as exc:
            self.violacoes.append(f"agent.command.ack fora do contrato: {exc}")
        except Exception:  # noqa: BLE001
            pass
        return None

__all__ = [
    "AgentSimulado",
    "ConexaoRecusada",
    "PacoteAdulterado",
    "Queda",
    "Recebida",
    "RecusaDoPortal",
    "RecusaHttp",
    "SemAprovacao",
    "SemCommit",
    "UrlDeOutraOrigem",
]
