"""Versões do Portal Biason e anéis (Fase 4 do plano do Agent). As versões vêm do projeto (``agent/versoes/``,
assinadas no PC de quem monta); o Portal confere, distribui pelos anéis e mostra o andamento.

- ``GET /agents/versoes``: as versões do projeto (válidas ou recusadas, com o motivo), a versão de cada anel, o piso
  e cada máquina (anel, versão atual, desejada e andamento da troca).
- ``POST /agents/versoes/{versao}/pausar`` (``{motivo}``), ``/retomar`` e ``/promover``: mudam o anel na hora e mandam
  o estado desejado novo às máquinas.
- ``PUT /maquinas/{machine_id}/anel`` (``{anel}``): ``piloto`` ou ``estavel``.

Ver: quem gerencia Máquinas ou vê Agents. Mudar: quem gerencia Máquinas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.access.api.dependencies import get_current_user
from modules.fleet.application.use_cases.versoes_do_agent import VersaoNaoEncontrada
from modules.fleet.domain.versoes_do_agent import AnelInvalido, validar_anel
from modules.fleet.infrastructure.repositories.sqlalchemy_direct_instances import SqlAlchemyMachineStore
from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.adapters import build_governance_adapters

router = APIRouter(tags=["fleet"])

VER = [Depends(precisa("maquinas.gerenciar", "agent.read"))]
MUDAR = [Depends(precisa("maquinas.gerenciar"))]


def _por(user: Any) -> str:
    return str(getattr(user, "id", "")) or "desconhecido"


def _visao(db: Session) -> dict[str, Any]:
    estado = montar_estado_desejado(db)
    return estado.versoes.visao(estado.repo.estados(), estado.repo.maquinas())


@router.get("/agents/versoes", dependencies=VER)
def versoes(db: Session = Depends(get_db)) -> dict[str, Any]:
    visao = _visao(db)
    db.commit()  # versão nova no projeto entra no piloto ao ser vista
    return visao


def _mudar(db: Session, versao: str, acao: str, user: Any, motivo: str | None = None) -> dict[str, Any]:
    estado = montar_estado_desejado(db)
    try:
        if acao == "pausar":
            estado.versoes.pausar(versao, _por(user), motivo or "pausada no Portal")
        elif acao == "retomar":
            estado.versoes.retomar(versao, _por(user))
        else:
            estado.versoes.promover(versao, _por(user))
    except VersaoNaoEncontrada:
        db.rollback()
        raise HTTPException(status_code=404, detail="Essa versão não está no projeto ou não passou na conferência.") from None
    estado.atualizar()
    visao = estado.versoes.visao(estado.repo.estados(), estado.repo.maquinas())
    db.commit()
    avisar(estado.agents_avisar)
    return visao


@router.post("/agents/versoes/{versao}/pausar", dependencies=MUDAR)
def pausar(versao: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
           user: Any = Depends(get_current_user)) -> dict[str, Any]:
    motivo = str(corpo.get("motivo") or "").strip()[:300] or None
    return _mudar(db, versao, "pausar", user, motivo)


@router.post("/agents/versoes/{versao}/retomar", dependencies=MUDAR)
def retomar(versao: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    return _mudar(db, versao, "retomar", user)


@router.post("/agents/versoes/{versao}/promover", dependencies=MUDAR)
def promover(versao: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    return _mudar(db, versao, "promover", user)


@router.put("/maquinas/{machine_id}/anel", dependencies=MUDAR)
def mudar_anel(machine_id: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
               user: Any = Depends(get_current_user)) -> dict[str, Any]:
    try:
        anel = validar_anel(corpo.get("anel"))
    except AnelInvalido as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    maquina = SqlAlchemyMachineStore(db).obter(machine_id)
    if maquina is None:
        raise HTTPException(status_code=404, detail="Máquina não encontrada.")
    antes = maquina.anel
    estado = montar_estado_desejado(db)
    estado.repo.anel_da_maquina(machine_id, anel)
    if antes != anel:
        build_governance_adapters(db).audit.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="user", actor_id=_por(user), action="maquina.anel_alterado",
            resource_type="machine", resource_id=machine_id, before={"anel": antes}, after={"anel": anel},
            occurred_at=datetime.now(UTC)))
    estado.atualizar(machine_id)
    db.commit()
    avisar(estado.agents_avisar)
    return {"id": machine_id, "anel": anel}
