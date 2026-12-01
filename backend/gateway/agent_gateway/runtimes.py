"""Rotas HTTPS do Agent para baixar um runtime das automações (Fase 5), sempre com a sessão dele.

- ``GET /api/v1/agent-gateway/runtimes/{chave}/{versao}/manifesto``: o envelope assinado (``contracts/release/v1``);
- ``GET /api/v1/agent-gateway/runtimes/{chave}/{versao}/pacote``: o ``runtime.zip``.

Só sai versão do projeto (``agent/runtimes/``) que passa na cadeia inteira no Portal; o Agent confere tudo de novo,
com a raiz embutida nele. A versão que a automação usa vem do pacote assinado dela. Versão que não existe ou não vale:
404, e o motivo vai para a auditoria (``agent.runtime.recusado``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado
from gateway.agent_gateway.tentativas import auditar_recusa
from infrastructure.database import get_session_factory
from modules.catalog.application.runtimes import RuntimeNaoEncontrado
from modules.catalog.infrastructure.publicacao import montar_runtimes

router = APIRouter(prefix="/agent-gateway", tags=["agent-gateway"])


def _abrir(fabrica: Any, request: Request, agente: AgentAutenticado, chave: str, versao: str) -> tuple[bytes, Any] | JSONResponse:
    with fabrica() as db:
        try:
            return montar_runtimes(db).abrir(chave, versao)
        except RuntimeNaoEncontrado as exc:
            auditar_recusa(db, request, agente, acao="agent.runtime.recusado", recurso=f"{chave[:40]}/{versao[:38]}",
                           motivo=str(exc)[:500])
            return JSONResponse(status_code=404, content={"erro": "runtime indisponível"})


@router.get("/runtimes/{chave}/{versao}/manifesto")
def manifesto(chave: str, versao: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
              fabrica: Any = Depends(get_session_factory)) -> Any:
    aberto = _abrir(fabrica, request, agente, chave, versao)
    if isinstance(aberto, JSONResponse):
        return aberto
    return Response(aberto[0], media_type="application/json", headers={"Cache-Control": "no-store"})


@router.get("/runtimes/{chave}/{versao}/pacote")
def pacote(chave: str, versao: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
           fabrica: Any = Depends(get_session_factory)) -> Any:
    aberto = _abrir(fabrica, request, agente, chave, versao)
    if isinstance(aberto, JSONResponse):
        return aberto
    return FileResponse(aberto[1], media_type="application/zip", filename=f"{chave}-{versao}.zip",
                        headers={"Cache-Control": "no-store"})
