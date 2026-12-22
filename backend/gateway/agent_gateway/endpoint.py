"""WebSocket do Agent: ``/api/v1/agent-gateway/connect`` (contrato em ``contracts/README.md``).

Antes de abrir: ``Authorization: Bearer ast_…`` conferido. Sem sessão válida o WebSocket não abre; a
resposta HTTP 401 leva no corpo o payload de um ``portal.error AUTHENTICATION_FAILED`` (não há
envelope porque ainda não há conexão). Sem suporte do servidor a essa resposta, fecha com 1008.

Depois de abrir, toda mensagem do Portal tem envelope completo com a identidade da sessão, inclusive
o ``portal.error`` do handshake. A primeira mensagem tem de ser um ``agent.connect`` válido em até
``handshake_timeout_seconds``.

Cada quadro: binário fecha com 1003; acima de ``max_frame_bytes`` fecha com 1009 (o uvicorn sobe com
``--ws-max-size 1048576`` e já corta antes); acima do limite de mensagens por segundo, ``portal.error
RATE_LIMITED``; fora do contrato, ``portal.error`` com o código do validador e a conexão continua.
Fecham a conexão só: autenticação/handshake/identidade (1008), protocolo (4003), revogado, quarentena
ou desligado (4001), sessão vencida sem sucessora (4010), recusas demais (4008) e banco fora seguido
(1011). Sem mensagem nenhuma por mais que o prazo de presença, a conexão é solta com 1000.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import anyio
import anyio.to_thread
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.exc import InterfaceError, OperationalError

from gateway.agent_gateway.authentication import AgentAutenticado, autenticar_token, token_do_cabecalho
from gateway.agent_gateway.command_delivery import MAX_WAIT_SECONDS, deliver_pending_commands
from gateway.agent_gateway.connection_manager import GatewayConnection, connection_manager
from gateway.agent_gateway.errors import AuthenticationFailed, GatewayError, ProtocolNegotiationFailed, portal_error_payload
from gateway.agent_gateway.limits import GatewayLimits, load_gateway_limits
from gateway.agent_gateway.message_router import route_agent_message
from gateway.agent_gateway.outbound import (
    OutboundInvalid,
    check_outbound,
    portal_ack,
    portal_disconnect,
    portal_envelope,
    portal_error,
)
from gateway.agent_gateway.protocol_negotiation import MINIMUM_PROTOCOL_VERSION, negotiate_protocol
from gateway.agent_gateway.rate_limit import ConnectionRateLimiter, RefusalCounter
from infrastructure.database import SessionLocal
from modules.dispatch.infrastructure.repositories import SqlAlchemyAgentCommandStore
from modules.fleet.application.use_cases import RecordAgentConnected, RecordAgentDisconnected
from modules.fleet.application.use_cases.cadastro_agent import (
    ConferirConexaoAberta,
    ConferirConexaoNova,
    Corte,
    RegistrarHostnameDaConexao,
)
from modules.fleet.domain.errors import FleetError
from modules.fleet.infrastructure.adapters import build_fleet_adapters
from modules.fleet.infrastructure.repositories.sqlalchemy_agent_cadastro import SqlAlchemyAgentCadastroStore
from modules.shared.infrastructure.contracts import AGENT_TO_PORTAL, ContractViolation, validate_message
from modules.telemetry.infrastructure.orm.models import EventAcknowledgementRecord, ExecutionEventRecord
from modules.shared.infrastructure.avisos import CANAL_COMANDOS, CANAL_DESPACHO
from modules.telemetry.infrastructure.realtime.postgres import CANAL_AGENT, esperar_aviso, notificar, ouvinte

# O fim de uma tentativa (ou a recusa da oferta) muda o que a fila pode entregar.
TERMINAIS_DO_AGENT = frozenset({"execution.completed", "execution.failed", "execution.cancelled", "execution.timed_out",
                                "execution.rejected"})

logger = logging.getLogger(__name__)

# A conexão relê a identidade a cada aviso do canal do Agent e, sem aviso, a cada tantos segundos.
RELEITURA_DA_IDENTIDADE_S = 5.0
# Falhas de banco seguidas ao processar mensagens: na terceira, a conexão fecha com 1011.
FALHAS_DE_BANCO_SEGUIDAS = 3
HANDSHAKE = "agent.connect"
_MESSAGE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{7,127}")

router = APIRouter()


@router.get("/agent-gateway/health")
async def gateway_health() -> dict[str, Any]:
    return {
        "status": "ok",
        "component": "agent_gateway",
        "connected_agents": await connection_manager.count(),
    }


@router.get("/agent-gateway/readiness")
async def gateway_readiness() -> dict[str, Any]:
    def ler() -> tuple[int, int, int]:
        with SessionLocal() as db:
            db.execute(text("select 1"))
            return (SqlAlchemyAgentCommandStore(db).count_pending_or_sent(),
                    int(db.scalar(select(func.count(ExecutionEventRecord.id))) or 0),
                    int(db.scalar(select(func.count(EventAcknowledgementRecord.execution_attempt_id))) or 0))

    pending_commands, telemetry_events, telemetry_acknowledgements = await asyncio.to_thread(ler)
    return {
        "status": "ready",
        "component": "agent_gateway",
        "checks": {
            "database": "ok",
            "connected_agents": await connection_manager.count(),
            "command_delivery": {"pending_or_sent_commands": pending_commands},
            "telemetry_ingestion": {"events": telemetry_events, "acknowledgements": telemetry_acknowledgements},
        },
    }


@router.websocket("/agent-gateway/connect")
async def connect_agent(websocket: WebSocket) -> None:
    """``Authorization: Bearer ast_…``. A sessão é conferida ANTES do accept: sem sessão válida de um
    Agent aprovado, o WebSocket nem abre (HTTP 401 com o payload do ``portal.error``)."""
    limits = load_gateway_limits()
    try:
        autenticado = await asyncio.to_thread(_autenticar_conexao, websocket)
    except AuthenticationFailed:
        await _recusar_antes_de_abrir(websocket, 401, "AUTHENTICATION_FAILED", "Sessão do Agent inválida.")
        return
    except Exception:  # noqa: BLE001 - banco fora: o Agent tenta de novo com espera
        logger.exception("falha ao conferir a sessão do Agent")
        await _recusar_antes_de_abrir(websocket, 503, "GATEWAY_INTERNAL_ERROR", "Portal indisponível; tente de novo.")
        return
    await websocket.accept()
    await AgentConnection(websocket, autenticado, limits).run()


class AgentConnection:
    """Uma conexão aberta de um Agent: handshake, leitura, entrega de comandos e vigia da identidade."""

    def __init__(self, websocket: WebSocket, autenticado: AgentAutenticado, limits: GatewayLimits) -> None:
        self.websocket = websocket
        self.autenticado = autenticado
        self.agent_id = autenticado.agent_id
        self.agent_instance_id = autenticado.agent_instance_id
        self.limits = limits
        self.connection_id = f"conn_{uuid4().hex}"
        self.protocol_version = MINIMUM_PROTOCOL_VERSION
        self.idle_timeout = float(limits.idle_timeout_seconds)
        self.registered = False
        self.closed = False
        self.rate = ConnectionRateLimiter(limits.rate_limit)
        self.refusals = RefusalCounter(limits.refusals_before_disconnect, limits.refusals_window_seconds)
        self.database_failures = 0
        self._send_lock = asyncio.Lock()
        # O banco desta conexão, uma operação por vez (mensagem ou entrega), sempre fora do laço.
        self._db_lock = asyncio.Lock()

    @staticmethod
    def _session() -> Any:
        return SessionLocal()  # lido na hora (os testes trocam o SessionLocal do módulo)

    # ------------------------------------------------------------------ ciclo

    async def run(self) -> None:
        tasks: list[asyncio.Task] = []
        try:
            if not await self._handshake():
                return
            tasks = [
                asyncio.create_task(self._guard(self._delivery_loop(), "entrega de comandos")),
                asyncio.create_task(self._guard(self._watch_identity(), "vigia da identidade")),
            ]
            await self._read_loop()
        except WebSocketDisconnect:
            pass
        except Exception:  # noqa: BLE001 - nunca derruba o processo; a conexão fecha com 1011
            logger.exception("conexão do Agent %s caiu por erro interno", self.agent_id)
            await self._close(1011)
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                try:
                    await task
                except BaseException:  # noqa: BLE001 - CancelledError ou erro já registrado
                    pass
            if self.registered:
                # Protegido do cancelamento: sem isso, a queda podia não ser gravada e o Agent ficava "online".
                with anyio.CancelScope(shield=True):
                    await connection_manager.unregister(self.agent_id, self.connection_id)
                    await anyio.to_thread.run_sync(self._record_disconnected)

    async def _guard(self, coroutine: Any, name: str) -> None:
        try:
            await coroutine
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("%s do Agent %s parou; a conexão fecha", name, self.agent_id)
            await self._close(1011)

    async def _receive(self, timeout: float) -> dict[str, Any] | None | str:
        """O próximo quadro; ``None`` se a conexão acabou; ``"timeout"`` se nada chegou no prazo."""
        if self.closed:
            return None
        try:
            message = await asyncio.wait_for(self.websocket.receive(), timeout=timeout)
        except TimeoutError:
            return "timeout"
        except RuntimeError:  # outra tarefa já fechou a conexão
            return None
        if message.get("type") == "websocket.disconnect":
            self.closed = True
            return None
        return message

    # ------------------------------------------------------------------ handshake

    async def _handshake(self) -> bool:
        message = await self._receive(self.limits.handshake_timeout_seconds)
        if message == "timeout":
            return await self._refuse(GatewayError("agent.connect não chegou no prazo.", code="HANDSHAKE_INVALID"), None)
        if message is None:
            return False
        frame = await self._frame(message)
        if frame is None:
            return False
        texto, tamanho = frame
        envelope = _parse(texto)
        message_id = _message_id(envelope)
        erro = validate_message(envelope, AGENT_TO_PORTAL, size_bytes=tamanho)
        if erro is not None or envelope.get("message_type") != HANDSHAKE:
            detalhe = erro.message if erro is not None else "a primeira mensagem tem de ser agent.connect"
            caminho = (erro.path if erro is not None else "/message_type") or None
            return await self._refuse(GatewayError(detalhe, code="HANDSHAKE_INVALID", path=caminho), message_id)
        if not await self._same_identity(envelope, message_id):
            return False
        payload = envelope["payload"]
        try:
            negotiated = negotiate_protocol(payload["supported_protocol_versions"])
        except ProtocolNegotiationFailed as exc:
            await self._send_checked(portal_error(self.agent_id, self.agent_instance_id, exc.code, exc.message,
                                                  correlation_id=message_id, path="/payload/supported_protocol_versions"))
            await self._disconnect("protocol_upgrade_required", 4003)
            return False
        self.protocol_version = negotiated.selected_protocol_version

        try:
            await asyncio.to_thread(_registrar_hostname, self.agent_id, payload.get("hostname"))
            connected_payload = await asyncio.to_thread(self._record_connected, payload)
        except FleetError:
            logger.info("Agent %s não pôde conectar (desligado ou removido)", self.agent_id)
            await self._disconnect("disabled", 4001)
            return False
        self.registered = True
        previous = await connection_manager.register(GatewayConnection(
            self.agent_id, self.agent_instance_id, self.connection_id, self.websocket, replaced=self._replaced))
        if previous is not None and previous.connection_id != self.connection_id:
            await _close_previous(previous)
        self.idle_timeout = float(max(self.limits.idle_timeout_seconds, connected_payload["offline_after_seconds"]))

        connected = portal_envelope("agent.connected", connected_payload, agent_id=self.agent_id,
                                    agent_instance_id=self.agent_instance_id, correlation_id=message_id,
                                    protocol_version=self.protocol_version)
        try:
            check_outbound(connected)
        except OutboundInvalid:
            await self._close(1011)
            return False
        enviado = await self._send(connected)
        await asyncio.to_thread(notificar, CANAL_DESPACHO)  # a máquina voltou: o que espera por ela sai na hora
        return enviado

    def _record_connected(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._session() as db:
            adapters = build_fleet_adapters(db)
            _, connected_payload = RecordAgentConnected(
                adapters.agents, adapters.instances, adapters.connections, adapters.configurations,
                adapters.audit, adapters.outbox, adapters.transaction,
            ).execute(
                self.agent_id, self.agent_instance_id, self.connection_id, self.protocol_version,
                payload.get("agent_version"),
                minimum_protocol_version=MINIMUM_PROTOCOL_VERSION,
                limits=self.limits.websocket_block(),
                process_started_at=payload.get("started_at"),
            )
            desejada = _estado_desejado_na_conexao(db, self.agent_id, payload.get("desired_state_revision_applied"))
            if desejada is not None:
                connected_payload["desired_agent_version"] = desejada
        return connected_payload

    def _record_disconnected(self) -> None:
        try:
            with self._session() as db:
                adapters = build_fleet_adapters(db)
                RecordAgentDisconnected(adapters.agents, adapters.instances, adapters.connections, adapters.audit,
                                        adapters.outbox, adapters.transaction).execute(
                    self.agent_id, self.agent_instance_id, self.connection_id, "websocket_closed")
        except Exception:  # noqa: BLE001 - a presença corrige pelo heartbeat que falta
            logger.exception("falha ao registrar a queda da conexão do Agent %s", self.agent_id)

    async def _replaced(self) -> None:
        await self._disconnect("replaced_by_new_connection", 4000)

    # ------------------------------------------------------------------ leitura

    async def _read_loop(self) -> None:
        while not self.closed:
            message = await self._receive(self.idle_timeout)
            if message == "timeout":
                logger.info("Agent %s sem mensagem há %ss; conexão solta", self.agent_id, self.idle_timeout)
                await self._close(1000)
                return
            if message is None:
                return
            if not await self._handle(message):
                return

    async def _frame(self, message: dict[str, Any]) -> tuple[str, int] | None:
        """O texto do quadro e o tamanho em bytes; fecha com 1003 (binário) ou 1009 (grande)."""
        texto = message.get("text")
        if texto is None:
            await self._close(1003)
            return None
        tamanho = len(texto.encode("utf-8"))
        if tamanho > self.limits.max_frame_bytes:
            await self._close(1009)
            return None
        return texto, tamanho

    async def _handle(self, message: dict[str, Any]) -> bool:
        """Uma mensagem depois do handshake. ``False``: a conexão fechou."""
        frame = await self._frame(message)
        if frame is None:
            return False
        texto, tamanho = frame
        envelope = _parse(texto)
        message_id = _message_id(envelope)
        espera_ms = self.rate.admit(tamanho)
        if espera_ms is not None:
            return await self._refuse(GatewayError("Mensagens demais; reenvie depois da espera.", code="RATE_LIMITED",
                                                   retry_after_ms=espera_ms), message_id)
        if envelope is None:
            return await self._refuse(GatewayError("A mensagem não é JSON.", code="ENVELOPE_INVALID"), None)
        erro = validate_message(envelope, AGENT_TO_PORTAL, size_bytes=tamanho)
        if erro is not None:
            return await self._refuse(GatewayError(erro.message, code=erro.code, path=erro.path or None), message_id)
        if not await self._same_identity(envelope, message_id):
            return False
        skew = _clock_skew_seconds(envelope["sent_at"])
        if envelope["message_type"] != HANDSHAKE and skew > self.limits.clock_skew_seconds:
            return await self._refuse(GatewayError(
                f"sent_at a {int(skew)} s do relógio do Portal; corrija pelo portal_time.", code="CLOCK_SKEW",
                path="/sent_at"), message_id)

        try:
            async with self._db_lock:
                routed = await asyncio.to_thread(self._rotear, envelope)
        except GatewayError as exc:
            self.database_failures = 0
            return await self._refuse(exc, message_id)
        except (OperationalError, InterfaceError):
            self.database_failures += 1
            logger.exception("banco indisponível ao processar %s do Agent %s (message_id %s)", envelope["message_type"],
                             self.agent_id, message_id)
            interno = GatewayError("Falha pontual do Portal; reenvie com espera.", code="GATEWAY_INTERNAL_ERROR")
            if self.database_failures >= FALHAS_DE_BANCO_SEGUIDAS:
                await self._send_checked(portal_error(self.agent_id, self.agent_instance_id, interno.code,
                                                      interno.message, correlation_id=message_id))
                await self._close(1011)
                return False
            return await self._refuse(interno, message_id)
        except ContractViolation:
            raise
        except Exception:  # noqa: BLE001 - erro pontual: recusa e segue
            logger.exception("falha ao processar %s do Agent %s (message_id %s)", envelope["message_type"], self.agent_id,
                             message_id)
            return await self._refuse(GatewayError("Falha pontual do Portal; reenvie com espera.",
                                                   code="GATEWAY_INTERNAL_ERROR"), message_id)
        self.database_failures = 0
        if envelope["message_type"] in TERMINAIS_DO_AGENT:
            await asyncio.to_thread(notificar, CANAL_DESPACHO)  # a máquina ficou livre: o próximo job sai na hora
        ack = portal_ack(self.agent_id, self.agent_instance_id, envelope["message_id"], envelope["message_type"],
                         duplicate=routed.duplicate, result=routed.result)
        try:
            check_outbound(ack)
        except OutboundInvalid:
            return await self._refuse(GatewayError("Resposta do Portal fora do contrato.", code="GATEWAY_INTERNAL_ERROR"),
                                      message_id)
        return await self._send(ack)

    def _rotear(self, envelope: dict[str, Any]) -> Any:
        with self._session() as db:
            return route_agent_message(db, envelope)

    async def _same_identity(self, envelope: dict[str, Any], message_id: str | None) -> bool:
        if envelope["agent_id"] == self.agent_id and envelope["agent_instance_id"] == self.agent_instance_id:
            return True
        caminho = "/agent_id" if envelope["agent_id"] != self.agent_id else "/agent_instance_id"
        await self._refuse(GatewayError("Identidade da mensagem diferente da sessão.", code="IDENTITY_MISMATCH",
                                        path=caminho), message_id)
        return False

    # ------------------------------------------------------------------ respostas e fechamento

    async def _refuse(self, error: GatewayError, correlation_id: str | None) -> bool:
        """``portal.error``. Fatal fecha com o código do contrato; recusas demais na janela, 4008."""
        await self._send_checked(portal_error(self.agent_id, self.agent_instance_id, error.code, error.message,
                                              correlation_id=correlation_id, path=error.path,
                                              retry_after_ms=error.retry_after_ms))
        if error.fatal:
            await self._close(error.close_code or 1008)
            return False
        if self.refusals.record():
            await self._disconnect("too_many_errors", 4008)
            return False
        return True

    async def _send_checked(self, envelope: dict[str, Any]) -> bool:
        try:
            check_outbound(envelope)
        except OutboundInvalid:
            return False
        return await self._send(envelope)

    async def _send(self, envelope: dict[str, Any]) -> bool:
        async with self._send_lock:
            if self.closed:
                return False
            try:
                await self.websocket.send_text(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")))
                return True
            except Exception:  # noqa: BLE001 - a conexão caiu do outro lado
                self.closed = True
                return False

    async def _disconnect(self, reason: str, code: int) -> None:
        await self._send_checked(portal_disconnect(self.agent_id, self.agent_instance_id, reason))
        await self._close(code)

    async def _close(self, code: int) -> None:
        async with self._send_lock:
            if self.closed:
                return
            self.closed = True
            try:
                await self.websocket.close(code=code)
            except Exception:  # noqa: BLE001 - já fechada
                pass

    # ------------------------------------------------------------------ tarefas paralelas

    async def _delivery_loop(self) -> None:
        # Comando novo para este Agent (oferta, commit, cancelamento) acorda a entrega na hora (ADR-089); sem aviso,
        # a volta continua a cada 2 s no máximo.
        async with ouvinte.assinar(CANAL_COMANDOS, self.agent_id) as sinal:
            while not self.closed:
                sinal.clear()
                try:
                    espera = await deliver_pending_commands(self._session, self._send, self.agent_id,
                                                            self.agent_instance_id, self.limits,
                                                            protocol_version=self.protocol_version, trava=self._db_lock)
                except ContractViolation:
                    raise
                except Exception:  # noqa: BLE001 - banco fora: tenta na próxima volta
                    logger.exception("falha na entrega de comandos ao Agent %s", self.agent_id)
                    espera = MAX_WAIT_SECONDS
                await esperar_aviso(sinal, espera)

    async def _watch_identity(self) -> None:
        """Quarentena, revogação, desligamento ou sessão vencida sem sucessora derrubam a conexão:
        ``portal.disconnect`` e fechamento 4001 (identidade) ou 4010 (sessão vencida)."""
        sessao_id = self.autenticado.sessao_id
        async with ouvinte.assinar(CANAL_AGENT, self.agent_id) as sinal:
            while not self.closed:
                await esperar_aviso(sinal, RELEITURA_DA_IDENTIDADE_S)
                sessao_vigente, corte = await asyncio.to_thread(
                    _conferir_identidade, self.agent_id, self.agent_instance_id, sessao_id)
                if corte is None:
                    sessao_id = sessao_vigente or sessao_id
                    continue
                await self._disconnect(corte.motivo, corte.codigo)
                return


def _autenticar_conexao(websocket: WebSocket) -> AgentAutenticado:
    """Sessão válida de Agent aprovado e ligado, e sem sinal de identidade duplicada."""
    ip = websocket.client.host if websocket.client else None
    with SessionLocal() as db:
        autenticado = autenticar_token(db, token_do_cabecalho(websocket.headers.get("authorization")), ip=ip,
                                       user_agent=websocket.headers.get("user-agent"))
        adapters = build_fleet_adapters(db)
        pode = ConferirConexaoNova(SqlAlchemyAgentCadastroStore(db), adapters.commands, adapters.audit, db,
                                   avisar=lambda agent_id: notificar(CANAL_AGENT, agent_id)).execute(
            autenticado, agora=datetime.now(UTC))
    if not pode:
        raise AuthenticationFailed("Agent identity was quarantined.")
    return autenticado


async def _recusar_antes_de_abrir(websocket: WebSocket, status_code: int, code: str, message: str) -> None:
    """Recusa antes do accept: resposta HTTP com o payload do ``portal.error`` (sem envelope: ainda
    não há conexão nem identidade conferida)."""
    corpo = portal_error_payload(code, message)
    cabecalhos = {"WWW-Authenticate": "Bearer"} if status_code == 401 else {"Retry-After": "5"}
    try:
        await websocket.send_denial_response(JSONResponse(status_code=status_code, content=corpo, headers=cabecalhos))
    except RuntimeError:  # servidor sem a extensão de resposta HTTP no WebSocket
        await _safe_close(websocket, code=1008 if status_code == 401 else 1011)


def _estado_desejado_na_conexao(db: Any, agent_id: str, revisao_aplicada: Any) -> str | None:
    """Fase 4: o estado desejado da máquina em dia (e reenviado se o Agent ainda não aplicou). Falha aqui não impede
    a conexão: o Agent só fica sem a versão nova até a próxima."""
    from modules.fleet.infrastructure.distribuicoes import admitir_na_fila
    from modules.fleet.infrastructure.versoes_do_agent import montar_estado_desejado

    try:
        desejada = montar_estado_desejado(db).na_conexao(agent_id, revisao_aplicada)
        db.commit()
    except Exception:  # noqa: BLE001 - a conexão vale mesmo sem o estado desejado
        db.rollback()
        logger.exception("estado desejado do Agent %s não saiu na conexão", agent_id)
        return None
    # Fase 3: a máquina voltou; a fila da distribuição pode andar (transação própria, falha não derruba a conexão).
    admitir_na_fila(db)
    return desejada


def _registrar_hostname(agent_id: str, hostname: Any) -> None:
    with SessionLocal() as db:
        adapters = build_fleet_adapters(db)
        RegistrarHostnameDaConexao(SqlAlchemyAgentCadastroStore(db), adapters.audit, db).execute(
            agent_id, hostname, agora=datetime.now(UTC))


def _conferir_identidade(agent_id: str, agent_instance_id: str, sessao_id: str) -> tuple[str | None, Corte | None]:
    with SessionLocal() as db:
        return ConferirConexaoAberta(SqlAlchemyAgentCadastroStore(db)).execute(
            agent_id=agent_id, agent_instance_id=agent_instance_id, sessao_id=sessao_id, agora=datetime.now(UTC))


def _parse(texto: str) -> Any:
    try:
        return json.loads(texto)
    except ValueError:
        return None


def _message_id(envelope: Any) -> str | None:
    """O ``message_id`` da mensagem, quando legível (vira o ``correlation_id`` da resposta)."""
    if isinstance(envelope, dict) and isinstance(envelope.get("message_id"), str) and _MESSAGE_ID.fullmatch(envelope["message_id"]):
        return envelope["message_id"]
    return None


def _clock_skew_seconds(sent_at: str) -> float:
    enviado = datetime.fromisoformat(sent_at.replace("Z", "+00:00"))
    enviado = enviado.astimezone(UTC) if enviado.tzinfo is not None else enviado.replace(tzinfo=UTC)
    return abs((datetime.now(UTC) - enviado).total_seconds())


async def _safe_close(websocket: WebSocket, code: int) -> None:
    try:
        await websocket.close(code=code)
    except RuntimeError:
        pass


async def _close_previous(connection: GatewayConnection) -> None:
    """A conexão antiga do mesmo Agent sai: ``portal.disconnect replaced_by_new_connection`` e 4000."""
    try:
        if connection.replaced is not None:
            await connection.replaced()
            return
        await connection.websocket.send_text(json.dumps(portal_disconnect(
            connection.agent_id, connection.agent_instance_id, "replaced_by_new_connection")))
        await connection.websocket.close(code=4000)
    except Exception:  # noqa: BLE001 - a antiga pode já ter caído
        pass
