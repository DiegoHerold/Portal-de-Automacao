"""O que a automação pede durante a execução no modo agente (Fase 5, etapa 3), pelo núcleo do Agent, com a sessão dele.

- ``POST /api/v1/agent-gateway/attempts/{id}/segredos``: ``{"chaves": [...]}`` → ``{"segredos", "negados"}`` (sem cache);
- ``POST /api/v1/agent-gateway/attempts/{id}/emails``: o e-mail que o Portal manda pelo Graph;
- ``POST /api/v1/agent-gateway/attempts/{id}/emails/registro``: o e-mail que a máquina mandou.

A tentativa tem de ser deste Agent e desta instância (a sessão diz quem é) e estar ativa (commit em diante, até o fim);
senão 403 (de outro: não se diz qual) ou 409. O corpo e a resposta são os do modo direto (o SDK é o mesmo); o escopo
vem da tentativa, nunca do corpo. Cada entrega e cada recusa de segredo ficam na auditoria, com o Agent como autor.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from gateway import pedidos_da_automacao as pedidos
from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado
from gateway.agent_gateway.tentativas import _recusa, auditar_recusa
from infrastructure.database import get_session_factory
from modules.dispatch.application.use_cases.entrega_agent import (
    ESTADOS_DA_ENTRADA,
    TentativaDoAgent,
    TentativaRecusada,
    conferir_tentativa,
)
from modules.dispatch.infrastructure.repositories.sqlalchemy_entrega_agent import SqlAlchemyAgentAttemptReader
from modules.governance.infrastructure.repositories.sqlalchemy_segredos import SqlAlchemySegredos

router = APIRouter(prefix="/agent-gateway", tags=["agent-gateway"])


def _tentativa(db: Any, request: Request, agente: AgentAutenticado, attempt_id: str) -> TentativaDoAgent | JSONResponse:
    try:
        return conferir_tentativa(SqlAlchemyAgentAttemptReader(db).tentativa(attempt_id), agent_id=agente.agent_id,
                                  agent_instance_id=agente.agent_instance_id, estados=ESTADOS_DA_ENTRADA)
    except TentativaRecusada as exc:
        auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id, motivo=exc.motivo)
        return _recusa(exc)


def _contexto(db: Any, tentativa: TentativaDoAgent, agente: AgentAutenticado) -> Any:
    from modules.governance.application.segredos import ATIVAS
    from modules.telemetry.correio.correio import Contexto

    contexto = SqlAlchemySegredos(db).contexto_do_job(tentativa.task_execution_id, tentativa.id)
    if contexto is None or contexto[2] not in ATIVAS:
        return None
    return Contexto(origem="automacao", automation_id=contexto[0], execution_id=contexto[1],
                    job_id=tentativa.task_execution_id, instancia_id=agente.agent_id)


@router.post("/attempts/{attempt_id}/segredos")
async def segredos_da_tentativa(attempt_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                                fabrica: Any = Depends(get_session_factory)) -> Any:
    from modules.governance.api.segredos import segredos
    from modules.governance.application.segredos import QuemPede, SegredoInvalido

    corpo = await pedidos.corpo_json(request)
    if isinstance(corpo, JSONResponse):
        return corpo
    with fabrica() as db:
        tentativa = _tentativa(db, request, agente, attempt_id)
        if isinstance(tentativa, JSONResponse):
            return tentativa
        quem = QuemPede(task_execution_id=tentativa.task_execution_id, execution_attempt_id=tentativa.id,
                        instancia_id=agente.agent_id, ip=request.client.host if request.client else None,
                        user_agent=request.headers.get("user-agent"), tipo="agent")
        try:
            resposta = segredos(db).entregar(quem, corpo.get("chaves"))
            db.commit()
        except SegredoInvalido as exc:
            db.rollback()
            return pedidos.erro(409 if "não está ativa" in str(exc) else 400, str(exc))
    return JSONResponse(content=resposta, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


@router.post("/attempts/{attempt_id}/emails")
async def email_da_tentativa(attempt_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                             fabrica: Any = Depends(get_session_factory)) -> Any:
    corpo = await pedidos.corpo_json(request, pedidos.LIMITE_CORPO_DO_EMAIL)
    if isinstance(corpo, JSONResponse):
        return corpo
    with fabrica() as db:
        tentativa = _tentativa(db, request, agente, attempt_id)
        if isinstance(tentativa, JSONResponse):
            return tentativa
        contexto = _contexto(db, tentativa, agente)
        if contexto is None:
            return pedidos.erro(409, "esta execução não está ativa: e-mails só são pedidos durante a execução")
        return pedidos.pedir_email(db, contexto, corpo)


@router.post("/attempts/{attempt_id}/emails/registro")
async def registro_de_email_da_tentativa(attempt_id: str, request: Request,
                                         agente: AgentAutenticado = Depends(agent_autenticado),
                                         fabrica: Any = Depends(get_session_factory)) -> Any:
    corpo = await pedidos.corpo_json(request)
    if isinstance(corpo, JSONResponse):
        return corpo
    with fabrica() as db:
        tentativa = _tentativa(db, request, agente, attempt_id)
        if isinstance(tentativa, JSONResponse):
            return tentativa
        contexto = _contexto(db, tentativa, agente)
        if contexto is None:
            return pedidos.erro(409, "esta execução não está ativa")
        return pedidos.registrar_email(db, contexto, corpo)
