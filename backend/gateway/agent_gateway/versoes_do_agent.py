"""Rotas HTTPS do Agent para baixar uma versão do Portal Biason (Fase 4), sempre com a sessão dele.

- ``GET /api/v1/agent-gateway/agent/versoes/{versao}/manifesto``: o envelope assinado (``contracts/release/v1``);
- ``GET /api/v1/agent-gateway/agent/versoes/{versao}/pacote``: o ``nucleo.zip``.

Só sai versão do projeto que passa na cadeia inteira no Portal (o Agent confere tudo de novo, com a raiz embutida
nele). A declaração de chaves vem de ``GET /api/v1/agent-gateway/confianca/declaracao``. Versão que não existe ou não
vale: 404, e o motivo vai para a auditoria (``agent.versao.recusada``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado
from gateway.agent_gateway.tentativas import auditar_recusa
from infrastructure.database import get_session_factory
from modules.fleet.application.use_cases.versoes_do_agent import VersaoNaoEncontrada
from modules.fleet.infrastructure.versoes_do_agent import montar_versoes

router = APIRouter(prefix="/agent-gateway", tags=["agent-gateway"])


def _abrir(fabrica: Any, request: Request, agente: AgentAutenticado, versao: str) -> tuple[bytes, Any] | JSONResponse:
    with fabrica() as db:
        try:
            return montar_versoes(db).abrir(versao)
        except VersaoNaoEncontrada:
            auditar_recusa(db, request, agente, acao="agent.versao.recusada", recurso=versao[:80],
                           motivo="versão fora do projeto ou sem publicação válida")
            return JSONResponse(status_code=404, content={"erro": "versão indisponível"})


@router.get("/agent/versoes/{versao}/manifesto")
def manifesto(versao: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
              fabrica: Any = Depends(get_session_factory)) -> Any:
    aberto = _abrir(fabrica, request, agente, versao)
    if isinstance(aberto, JSONResponse):
        return aberto
    return Response(aberto[0], media_type="application/json", headers={"Cache-Control": "no-store"})


@router.get("/agent/versoes/{versao}/pacote")
def pacote(versao: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
           fabrica: Any = Depends(get_session_factory)) -> Any:
    aberto = _abrir(fabrica, request, agente, versao)
    if isinstance(aberto, JSONResponse):
        return aberto
    return FileResponse(aberto[1], media_type="application/zip", filename=f"portal-biason-{versao}.zip",
                        headers={"Cache-Control": "no-store"})
