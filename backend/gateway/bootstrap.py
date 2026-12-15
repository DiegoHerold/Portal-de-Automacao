from __future__ import annotations

from fastapi import APIRouter

from gateway.agent_gateway.cadastro import router as agent_cadastro_router
from gateway.agent_gateway.dados import router as agent_dados_router
from gateway.agent_gateway.endpoint import router as agent_gateway_router
from gateway.agent_gateway.pedidos import router as agent_pedidos_router
from gateway.agent_gateway.runtimes import router as agent_runtimes_router
from gateway.agent_gateway.tentativas import router as agent_tentativas_router
from gateway.agent_gateway.versoes_do_agent import router as agent_versoes_router

router = APIRouter()
router.include_router(agent_cadastro_router)
router.include_router(agent_tentativas_router)
router.include_router(agent_pedidos_router)
router.include_router(agent_versoes_router)
router.include_router(agent_runtimes_router)
router.include_router(agent_dados_router)
router.include_router(agent_gateway_router, tags=["agent-gateway"])
