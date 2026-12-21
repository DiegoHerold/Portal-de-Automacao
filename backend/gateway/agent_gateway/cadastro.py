"""Rotas HTTPS do Agent sem sessão: pedido de cadastro, desafio e sessão (seção 6 do plano).

Só conexão de saída da máquina. Corpo JSON de até 8 KB (``limits.json``), lido aos poucos e conferido
contra ``contracts/enrollment/v1`` (fora do schema: 422 com o campo). A entrada não dá acesso a
nada: o pedido fica pendente até um administrador aprovar em Máquinas. Recusa de credencial: 401
sem motivo; regra (chave já cadastrada): 422 sem motivo; excesso: 429. O motivo vai para a auditoria.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from infrastructure.database import get_session_factory
from modules.fleet.application.use_cases.cadastro_agent import (
    AbrirSessaoDoAgent,
    AgentDesabilitado,
    LimiteAtingido,
    PedidoInvalido,
    PedidoRecusado,
    PedirCadastro,
    PedirDesafioDoAgent,
    Recusado,
)
from modules.fleet.infrastructure import assinatura
from modules.fleet.infrastructure.adapters import build_fleet_adapters
from modules.fleet.infrastructure.repositories.sqlalchemy_agent_cadastro import SqlAlchemyAgentCadastroStore
from modules.governance.infrastructure.limites import ler_limite
from modules.shared.infrastructure.contracts import limits, validate_document
from modules.telemetry.infrastructure.realtime.postgres import CANAL_AGENT, notificar

router = APIRouter(prefix="/agent-gateway", tags=["agent-gateway"])

LIMITE_CORPO = limits()["https"]["max_json_body_bytes"]
ENROLLMENT_REQUEST = "enrollment/v1/enrollment-request.schema.json"
CHALLENGE_REQUEST = "enrollment/v1/challenge-request.schema.json"
SESSION_REQUEST = "enrollment/v1/session-request.schema.json"


def _agora() -> datetime:
    return datetime.now(UTC)


def _erro(codigo: int, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=codigo, content={"erro": mensagem})


def _ip(request: Request) -> str | None:
    # O uvicorn do Portal confia no X-Forwarded-For só vindo do nginx (--forwarded-allow-ips).
    return request.client.host if request.client else None


def _avisar(agent_id: str) -> None:
    notificar(CANAL_AGENT, agent_id)


async def _corpo(request: Request, schema: str) -> dict[str, Any] | JSONResponse:
    """O corpo JSON conferido contra o schema do contrato (``contracts/enrollment/v1``)."""
    if not (request.headers.get("content-type") or "").startswith("application/json"):
        return _erro(415, "envie Content-Type: application/json")
    bruto = b""
    async for parte in request.stream():
        bruto += parte
        if len(bruto) > LIMITE_CORPO:
            return _erro(413, "corpo grande demais")
    try:
        dados = json.loads(bruto or b"{}")
    except ValueError:
        return _erro(400, "JSON inválido")
    if not isinstance(dados, dict):
        return _erro(400, "esperado um objeto JSON")
    erro = validate_document(schema, dados)
    if erro is not None:
        return _erro(422, f"{erro.path or '(raiz)'}: {erro.message}")
    return dados


class _Uso:
    """Sessão de banco curta com o cadastro, os comandos e a auditoria."""

    def __init__(self, fabrica: Any) -> None:
        self.fabrica = fabrica

    def __enter__(self) -> "_Uso":
        self.db = self.fabrica()
        self.store = SqlAlchemyAgentCadastroStore(self.db)
        adapters = build_fleet_adapters(self.db)
        self.commands, self.audit = adapters.commands, adapters.audit
        return self

    def __exit__(self, *exc: Any) -> None:
        if exc[0] is not None:
            self.db.rollback()
        self.db.close()


@router.post("/enrollment")
async def pedir_cadastro(request: Request, fabrica: Any = Depends(get_session_factory)) -> Any:
    """201 com o pedido novo; 200 com o mesmo pedido se a chave já tem um pendente."""
    corpo = await _corpo(request, ENROLLMENT_REQUEST)
    if isinstance(corpo, JSONResponse):
        return corpo
    def gravar() -> Any:
        with _Uso(fabrica) as uso:
            try:
                resposta, criado = PedirCadastro(
                    uso.store, uso.audit, uso.db, assinatura,
                    max_pendentes=lambda: ler_limite(uso.db, "agent.max_pending"),
                ).execute(corpo, agora=_agora(), ip=_ip(request), user_agent=request.headers.get("user-agent"))
            except PedidoInvalido as exc:
                uso.db.rollback()
                return _erro(422, str(exc))
            except PedidoRecusado:
                return _erro(422, "pedido de cadastro recusado")
            except LimiteAtingido:
                return JSONResponse(status_code=429, content={"erro": "pedidos de cadastro demais; tente mais tarde"},
                                    headers={"Retry-After": "3600"})
        return JSONResponse(status_code=201 if criado else 200, content=resposta)

    return await run_in_threadpool(gravar)


@router.post("/session/challenge")
async def pedir_desafio(request: Request, fabrica: Any = Depends(get_session_factory)) -> Any:
    corpo = await _corpo(request, CHALLENGE_REQUEST)
    if isinstance(corpo, JSONResponse):
        return corpo
    def gravar() -> Any:
        with _Uso(fabrica) as uso:
            try:
                return PedirDesafioDoAgent(uso.store, uso.db).execute(corpo, agora=_agora())
            except PedidoInvalido as exc:
                return _erro(422, str(exc))
            except Recusado as exc:
                uso.db.rollback()
                _auditar_recusa(uso, corpo, exc.motivo, request)
                return _erro(401, "Agent não pode abrir sessão")

    return await run_in_threadpool(gravar)


@router.post("/session")
async def abrir_sessao(request: Request, fabrica: Any = Depends(get_session_factory)) -> Any:
    """200 sempre que a assinatura confere: com ``token`` só para o Agent aprovado; os outros
    recebem o status (pendente, recusado, em quarentena, revogado) para saber o que fazer. Aprovado mas desabilitado:
    403 ``AGENT_DISABLED``, sem token (volta quando alguém habilitar)."""
    corpo = await _corpo(request, SESSION_REQUEST)
    if isinstance(corpo, JSONResponse):
        return corpo
    def gravar() -> Any:
        with _Uso(fabrica) as uso:
            try:
                return AbrirSessaoDoAgent(uso.store, uso.commands, uso.audit, uso.db, assinatura.assinatura_confere,
                                          avisar=_avisar).execute(corpo, agora=_agora(), ip=_ip(request))
            except PedidoInvalido as exc:
                return _erro(422, str(exc))
            except Recusado:
                return _erro(401, "sessão recusada")
            except AgentDesabilitado:
                return JSONResponse(status_code=403, content={"erro": "Agent desabilitado no Portal", "codigo": "AGENT_DISABLED"})

    return await run_in_threadpool(gravar)


def _auditar_recusa(uso: _Uso, corpo: dict[str, Any], motivo: str, request: Request) -> None:
    from uuid import uuid4

    from modules.governance.domain.audit import AuditEvent

    agent_id = corpo.get("agent_id") if isinstance(corpo.get("agent_id"), str) else None
    try:
        uso.audit.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="agent", actor_id=(agent_id or "")[:80] or None,
            action="agent.desafio.recusado", resource_type="agent", resource_id=(agent_id or "desconhecido")[:80],
            metadata={"motivo": motivo}, ip=_ip(request), user_agent=request.headers.get("user-agent"),
            occurred_at=_agora()))
        uso.db.commit()
    except Exception:  # noqa: BLE001 - auditoria não derruba a resposta de recusa
        uso.db.rollback()
