"""Rota HTTPS do Agent para baixar o dump enviado pela tela (ADR-075, 15/12/2026), sempre com a sessão dele.

- ``GET /api/v1/agent-gateway/dados/operacoes/{operacao_id}/envio``: o conteúdo decifrado do dump que o passo
  ``restaurar`` desta operação usa (``origem.tipo = envio``). Só para o Agent da máquina da operação, com ela em
  andamento. O Agent confere tamanho e SHA-256 antes de restaurar; o Portal apaga o arquivo quando a operação termina.

Fora disso (operação de outra máquina, terminada, envio vencido ou apagado): 404, e o motivo vai para a auditoria.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado
from gateway.agent_gateway.tentativas import auditar_recusa
from infrastructure.database import get_session_factory
from modules.storage.dados.envios import montar_envios

router = APIRouter(prefix="/agent-gateway", tags=["agent-gateway"])


@router.get("/dados/operacoes/{operacao_id}/envio")
def baixar_envio(operacao_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                 fabrica: Any = Depends(get_session_factory)) -> Any:
    with fabrica() as db:
        envios = montar_envios(db)
        envio = envios.da_operacao(operacao_id[:40], agente.machine_id or "")
        if envio is None:
            auditar_recusa(db, request, agente, acao="agent.dados_envio.recusado", recurso=operacao_id[:80],
                           motivo="operação de outra máquina, terminada, ou envio vencido/apagado")
            db.commit()
            return JSONResponse(status_code=404, content={"erro": "envio indisponível"})
        envio.baixado_em = datetime.now(UTC)
        # O arquivo é lido depois de fechar a sessão: só o necessário, já carregado.
        foto = SimpleNamespace(id=envio.id, partes=envio.partes, chave_cifrada=envio.chave_cifrada)
        tamanho = envio.tamanho
        db.commit()
    return StreamingResponse(envios.ler(foto), media_type="application/octet-stream",
                             headers={"Content-Length": str(tamanho), "Cache-Control": "no-store"})
