"""O que a automação pede durante a execução no modo agente (Fase 5, etapa 3), pelo núcleo do Agent, com a sessão dele.

- ``POST /api/v1/agent-gateway/attempts/{id}/segredos``: ``{"chaves": [...]}`` → ``{"segredos", "negados"}`` (sem cache);
- ``POST /api/v1/agent-gateway/attempts/{id}/emails``: o e-mail que o Portal manda pelo Graph;
- ``POST /api/v1/agent-gateway/attempts/{id}/emails/registro``: o e-mail que a máquina mandou.
- ``POST /api/v1/agent-gateway/preparos/{chave}/{versao}/ambiente`` (Agent 0.5.0): as variáveis de ambiente da versão,
  com os valores, para os testes de prontidão e a execução.

A tentativa tem de ser deste Agent e desta instância (a sessão diz quem é) e estar ativa (commit em diante, até o fim);
senão 403 (de outro: não se diz qual) ou 409. O corpo e a resposta são os do modo direto (o SDK é o mesmo); o escopo
vem da tentativa, nunca do corpo. Cada entrega e cada recusa de segredo ficam na auditoria, com o Agent como autor.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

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
    from modules.catalog.infrastructure.requisitos import montar_requisitos
    from modules.governance.api.segredos import segredos
    from modules.governance.application.segredos import QuemPede, SegredoInvalido

    corpo = await pedidos.corpo_json(request)
    if isinstance(corpo, JSONResponse):
        return corpo
    def entregar() -> Any:
        with fabrica() as db:
            tentativa = _tentativa(db, request, agente, attempt_id)
            if isinstance(tentativa, JSONResponse):
                return tentativa
            quem = QuemPede(task_execution_id=tentativa.task_execution_id, execution_attempt_id=tentativa.id,
                            instancia_id=agente.agent_id, ip=request.client.host if request.client else None,
                            user_agent=request.headers.get("user-agent"), tipo="agent")
            try:
                resposta = segredos(db).entregar(quem, corpo.get("chaves"), substituicoes=montar_requisitos(db).substituicoes)
                db.commit()
            except SegredoInvalido as exc:
                db.rollback()
                return pedidos.erro(409 if "não está ativa" in str(exc) else 400, str(exc))
        return JSONResponse(content=resposta, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    return await run_in_threadpool(entregar)


@router.post("/attempts/{attempt_id}/emails")
async def email_da_tentativa(attempt_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                             fabrica: Any = Depends(get_session_factory)) -> Any:
    corpo = await pedidos.corpo_json(request, pedidos.LIMITE_CORPO_DO_EMAIL)
    if isinstance(corpo, JSONResponse):
        return corpo
    def pedir() -> Any:
        with fabrica() as db:
            tentativa = _tentativa(db, request, agente, attempt_id)
            if isinstance(tentativa, JSONResponse):
                return tentativa
            contexto = _contexto(db, tentativa, agente)
            if contexto is None:
                return pedidos.erro(409, "esta execução não está ativa: e-mails só são pedidos durante a execução")
            return pedidos.pedir_email(db, contexto, corpo)

    return await run_in_threadpool(pedir)


@router.post("/attempts/{attempt_id}/emails/registro")
async def registro_de_email_da_tentativa(attempt_id: str, request: Request,
                                         agente: AgentAutenticado = Depends(agent_autenticado),
                                         fabrica: Any = Depends(get_session_factory)) -> Any:
    corpo = await pedidos.corpo_json(request)
    if isinstance(corpo, JSONResponse):
        return corpo
    def registrar() -> Any:
        with fabrica() as db:
            tentativa = _tentativa(db, request, agente, attempt_id)
            if isinstance(tentativa, JSONResponse):
                return tentativa
            contexto = _contexto(db, tentativa, agente)
            if contexto is None:
                return pedidos.erro(409, "esta execução não está ativa")
            return pedidos.registrar_email(db, contexto, corpo)

    return await run_in_threadpool(registrar)


@router.post("/preparos/{chave}/{versao}/ambiente")
async def ambiente_do_preparo(chave: str, versao: str, request: Request,
                              agente: AgentAutenticado = Depends(agent_autenticado),
                              fabrica: Any = Depends(get_session_factory)) -> Any:
    """Agent 0.5.0: as variáveis de ambiente da versão com os valores, para o Agent pôr no processo dos testes de
    prontidão (``{"para": "teste"}``) ou da execução (``{"para": "execucao", "tentativa": id}``). Só a versão que a
    máquina deste Agent deve preparar (senão 404, sem dizer por quê); a tentativa, se vier, tem de ser desta sessão.
    Resposta ``{marca, variaveis: {NOME: valor}, faltando: [NOME], sensiveis: [NOME]}``, sem cache. Cada segredo
    entregue ou negado fica na auditoria (``segredo.entregue``), com o Agent como autor; o valor nunca."""
    from modules.catalog.application.requisitos import RequisitosRecusados
    from modules.catalog.infrastructure.requisitos import montar_requisitos
    from modules.fleet.infrastructure.preparos import versao_atribuida
    from modules.governance.application.segredos import QuemPede

    corpo = await pedidos.corpo_json(request)
    if isinstance(corpo, JSONResponse):
        return corpo
    para = corpo.get("para")
    if para not in ("teste", "execucao"):
        return pedidos.erro(400, "informe 'para': teste ou execucao")
    def entregar() -> Any:
        with fabrica() as db:
            version_id = (versao_atribuida(db, agente.machine_id, agente.agent_id, chave, versao)
                          if agente.machine_id and len(chave) <= 100 and len(versao) <= 64 else None)
            if version_id is None:
                auditar_recusa(db, request, agente, acao="agent.preparo.recusado", recurso=f"{chave}/{versao}"[:80],
                               motivo="ambiente pedido para versão que esta máquina não prepara")
                return pedidos.erro(404, "versão indisponível para esta máquina")
            job, tentativa_id = "", ""
            if para == "execucao":
                attempt_id = corpo.get("tentativa")
                if not isinstance(attempt_id, str) or not attempt_id:
                    return pedidos.erro(400, "informe a 'tentativa' da execução")
                tentativa = _tentativa(db, request, agente, attempt_id)
                if isinstance(tentativa, JSONResponse):
                    return tentativa
                job, tentativa_id = tentativa.task_execution_id, tentativa.id
            quem = QuemPede(task_execution_id=job, execution_attempt_id=tentativa_id, instancia_id=agente.agent_id,
                            ip=request.client.host if request.client else None,
                            user_agent=request.headers.get("user-agent"), tipo="agent")
            try:
                resposta = montar_requisitos(db).entregar(quem, version_id, agente.machine_id,
                                                          "testes de prontidão" if para == "teste" else "execução")
                db.commit()
            except RequisitosRecusados as exc:
                db.rollback()
                return pedidos.erro(exc.status, exc.mensagem)
        return JSONResponse(content=resposta, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})

    return await run_in_threadpool(entregar)
