"""O instalador do Agent para baixar (30/11/2026). Ele vem no projeto (``agent/instalador/``, montado por
``agent/build/montar.ps1 -ParaOProjeto``); o Portal só oferece.

- ``GET /agents/instalador``: a versão, o tamanho, o SHA-256 e o Portal para onde o instalador aponta.
- ``GET /agents/instalador/arquivo``: baixa o ``PortalBiasonSetup.exe`` (auditado), depois de conferir o SHA-256.

Quem gerencia Máquinas ou vê Agents.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.access.api.dependencies import get_current_user
from modules.fleet.application.use_cases.instalador_agent import InstaladorDoProjeto
from modules.fleet.domain.instalador import InstaladorInvalido
from modules.governance.infrastructure.adapters import build_governance_adapters

router = APIRouter(tags=["fleet"])

VER = [Depends(precisa("maquinas.gerenciar", "agent.read"))]


def _caso(db: Session) -> InstaladorDoProjeto:
    return InstaladorDoProjeto(Path(get_settings().pasta_do_instalador_do_agent), build_governance_adapters(db).audit,
                               lambda: datetime.now(UTC))


@router.get("/agents/instalador", dependencies=VER)
def instalador(db: Session = Depends(get_db)) -> dict[str, Any]:
    descricao = _caso(db).descricao()
    return {"disponivel": descricao is not None, "atual": descricao.resumo() if descricao else None}


@router.get("/agents/instalador/arquivo", dependencies=VER)
def baixar(request: Request, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> FileResponse:
    try:
        aberto = _caso(db).abrir(int(user.id), request.client.host if request.client else None)
    except InstaladorInvalido as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    if aberto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "O projeto ainda não tem o instalador do Portal Biason.")
    db.commit()
    descricao, caminho = aberto
    return FileResponse(caminho, media_type="application/vnd.microsoft.portable-executable",
                        filename=f"PortalBiasonSetup-{descricao.versao}.exe",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
