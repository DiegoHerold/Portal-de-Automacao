"""Autenticação do Agent: um lugar só para o WebSocket e as rotas HTTPS do Agent.

A credencial é a sessão curta ``ast_…`` (10 min) que sai do desafio assinado pela chave da máquina
(``gateway/agent_gateway/cadastro.py``). A sessão é presa ao Agent **e** à instância: quem a usa é
sempre aquele processo. Recusa responde 401 sem dizer o motivo; o motivo vai para a auditoria.

Nas rotas HTTPS do Agent::

    from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado

    @router.get("/agent-gateway/attempts/{attempt_id}/input")
    def entrada(attempt_id: str, agente: AgentAutenticado = Depends(agent_autenticado)) -> ...:
        # agente.agent_id, agente.agent_instance_id, agente.machine_id
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from gateway.agent_gateway.errors import AuthenticationFailed
from infrastructure.database import get_session_factory
from modules.fleet.application.use_cases.cadastro_agent import AgentAutenticado, AutenticarSessaoDoAgent, Recusado
from modules.fleet.infrastructure.repositories.sqlalchemy_agent_cadastro import SqlAlchemyAgentCadastroStore
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.repositories import SqlAlchemyAuditEventRepository

__all__ = ["AgentAutenticado", "agent_autenticado", "autenticar_token", "token_do_cabecalho"]


def token_do_cabecalho(authorization: str | None) -> str | None:
    """``Authorization: Bearer ast_…``. Credencial nunca vai na URL."""
    if not authorization:
        return None
    esquema, _, valor = authorization.partition(" ")
    if esquema.lower() != "bearer" or not valor.strip():
        return None
    return valor.strip()


def autenticar_token(db: Session, token: str | None, *, ip: str | None = None,
                     user_agent: str | None = None) -> AgentAutenticado:
    """Confere a sessão. Recusa: ``AuthenticationFailed`` (o motivo fica na auditoria)."""
    agora = datetime.now(UTC)
    try:
        return AutenticarSessaoDoAgent(SqlAlchemyAgentCadastroStore(db)).execute(token=token, agora=agora)
    except Recusado as exc:
        db.rollback()
        _auditar_recusa(db, exc.motivo, ip=ip, user_agent=user_agent, agora=agora)
        raise AuthenticationFailed("Agent session is not valid.") from exc


def agent_autenticado(request: Request, fabrica: Any = Depends(get_session_factory)) -> AgentAutenticado:
    """Dependência das rotas HTTPS do Agent: 401 sem sessão válida de um Agent aprovado e ligado."""
    with fabrica() as db:
        try:
            return autenticar_token(db, token_do_cabecalho(request.headers.get("authorization")),
                                    ip=request.client.host if request.client else None,
                                    user_agent=request.headers.get("user-agent"))
        except AuthenticationFailed as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="sessão do Agent inválida",
                                headers={"WWW-Authenticate": "Bearer"}) from exc


def _auditar_recusa(db: Session, motivo: str, *, ip: str | None, user_agent: str | None, agora: datetime) -> None:
    try:
        SqlAlchemyAuditEventRepository(db).append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="agent", actor_id=None, action="agent.sessao.recusada",
            resource_type="agent", resource_id="desconhecido", metadata={"motivo": motivo}, ip=ip,
            user_agent=user_agent, occurred_at=agora))
        db.commit()
    except Exception:  # noqa: BLE001 - auditoria não muda a resposta de recusa
        db.rollback()
