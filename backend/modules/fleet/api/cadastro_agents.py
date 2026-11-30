"""Cadastro de Agents pelo administrador (tela Máquinas): pedidos, aprovar, recusar, quarentena,
revogar, aprovar de novo e apagar o revogado (``DELETE /agents/{agent_id}``). Tudo exige ``maquinas.gerenciar`` (o Admin passa sempre) e é auditado.

Registrado antes das rotas ``/agents/{agent_id}`` (o caminho ``/agents/cadastros`` vem primeiro).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.access.api.dependencies import get_current_user
from modules.fleet.application.use_cases.cadastro_agent import (
    ApagarAgentRevogado,
    AprovarCadastro,
    CodigoErrado,
    Conflito,
    ListarCadastros,
    MudarIdentidadeDoAgent,
    NaoEncontrado,
    PedidoInvalido,
    RecusarCadastro,
    TransicaoInvalida,
)
from modules.fleet.infrastructure.adapters import build_fleet_adapters
from modules.fleet.infrastructure.repositories.sqlalchemy_agent_cadastro import SqlAlchemyAgentCadastroStore
from modules.fleet.infrastructure.repositories.sqlalchemy_direct_instances import SqlAlchemyMachineStore
from modules.governance.infrastructure.limites import ler_limite
from modules.telemetry.infrastructure.realtime.postgres import CANAL_AGENT, notificar

router = APIRouter(tags=["fleet"])
GERENCIA_MAQUINAS = [Depends(precisa("maquinas.gerenciar"))]


def _por(user: Any) -> str:
    return str(getattr(user, "id", "")) or "desconhecido"


def _agora() -> datetime:
    return datetime.now(UTC)


def _avisar(agent_id: str) -> None:
    notificar(CANAL_AGENT, agent_id)


def _erro_http(db: Session, exc: Exception) -> HTTPException:
    db.rollback()
    if isinstance(exc, NaoEncontrado):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, (PedidoInvalido, CodigoErrado)):
        return HTTPException(status_code=422, detail=str(exc))
    return HTTPException(status_code=409, detail=str(exc))


_ERROS = (NaoEncontrado, PedidoInvalido, CodigoErrado, Conflito, TransicaoInvalida)


@router.get("/agents/cadastros", dependencies=GERENCIA_MAQUINAS)
def listar_cadastros(todos: bool = Query(default=False), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pedidos pendentes; com ``todos=1``, também os recusados e vencidos dos últimos 30 dias."""
    return {"cadastros": ListarCadastros(SqlAlchemyAgentCadastroStore(db), db).execute(todos=todos, agora=_agora())}


@router.post("/agents/cadastros/{pedido_id}/aprovar", dependencies=GERENCIA_MAQUINAS)
def aprovar_cadastro(pedido_id: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                     user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """``{codigo_conferencia, maquina_id | nova_maquina: {nome}, tipo, horario_da_pessoa?,
    simultaneas_segundo_plano?}``. Código diferente do da máquina: 422."""
    adapters = build_fleet_adapters(db)
    try:
        return AprovarCadastro(
            SqlAlchemyAgentCadastroStore(db), SqlAlchemyMachineStore(db), adapters.agents, adapters.configurations,
            adapters.audit, db, max_cadastrados=lambda: ler_limite(db, "agent.max_registered"),
        ).execute(pedido_id, corpo, por=_por(user), agora=_agora())
    except _ERROS as exc:
        raise _erro_http(db, exc) from exc


@router.post("/agents/cadastros/{pedido_id}/recusar", dependencies=GERENCIA_MAQUINAS)
def recusar_cadastro(pedido_id: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
                     user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    try:
        return RecusarCadastro(SqlAlchemyAgentCadastroStore(db), adapters.audit, db).execute(
            pedido_id, motivo=corpo.get("motivo"), por=_por(user), agora=_agora())
    except _ERROS as exc:
        raise _erro_http(db, exc) from exc


def _mudar_identidade(acao: str, agent_id: str, corpo: dict[str, Any], db: Session, user: Any) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    try:
        return MudarIdentidadeDoAgent(SqlAlchemyAgentCadastroStore(db), adapters.commands, adapters.audit, db,
                                      avisar=_avisar).execute(
            agent_id, acao, por=_por(user), agora=_agora(), motivo=corpo.get("motivo"))
    except _ERROS as exc:
        raise _erro_http(db, exc) from exc


@router.post("/agents/{agent_id}/quarentena", dependencies=GERENCIA_MAQUINAS)
def quarentena(agent_id: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
               user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Corta as sessões e a conexão na hora. Volta com ``reaprovar``."""
    return _mudar_identidade("quarentena", agent_id, corpo, db, user)


@router.post("/agents/{agent_id}/revogar", dependencies=GERENCIA_MAQUINAS)
def revogar(agent_id: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Definitivo: para voltar, a máquina pede um cadastro novo (com chave nova)."""
    return _mudar_identidade("revogar", agent_id, corpo, db, user)


@router.delete("/agents/{agent_id}", dependencies=GERENCIA_MAQUINAS)
def apagar(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Só revogado (409 nos outros). Some das telas; o histórico e a auditoria ficam."""
    adapters = build_fleet_adapters(db)
    try:
        return ApagarAgentRevogado(SqlAlchemyAgentCadastroStore(db), adapters.audit, db).execute(
            agent_id, por=_por(user), agora=_agora())
    except _ERROS as exc:
        raise _erro_http(db, exc) from exc


@router.post("/agents/{agent_id}/reaprovar", dependencies=GERENCIA_MAQUINAS)
def reaprovar(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Tira da quarentena (aprova de novo na mesma máquina)."""
    return _mudar_identidade("reaprovar", agent_id, {}, db, user)
