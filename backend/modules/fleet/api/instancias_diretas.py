"""Administração das instâncias diretas e do cadastro de máquinas (admin ou gestor)."""

from __future__ import annotations

import socket
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.dependencies import get_current_user
from modules.access.application.use_cases import PermissionChecker
from modules.access.domain import AuthorizationDenied
from modules.access.infrastructure.adapters import build_access_adapters
from modules.fleet.application.remover_maquina import MaquinaNaoEncontrada, MaquinaOcupada, PrecisaConfirmar, RemoverMaquina
from modules.fleet.application.use_cases.instancias_diretas import DecidirInstancia, GerarCodigoDeInscricao
from modules.fleet.domain.instancia_direta import TransicaoInvalida
from modules.fleet.domain.maquina import CAMPOS, CampoDaMaquinaInvalido, campos_da_maquina
from modules.fleet.infrastructure.repositories.sqlalchemy_direct_instances import (
    SqlAlchemyDirectInstanceStore,
    SqlAlchemyMachineStore,
)
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.adapters import build_governance_adapters

router = APIRouter(tags=["fleet"])


def _gestor(db: Session, user: Any) -> str:
    try:
        PermissionChecker(build_access_adapters(db).access).ensure_permission(user, "maquinas.gerenciar")
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail="O seu papel não gerencia máquinas.") from exc
    return str(getattr(user, "id", "")) or "desconhecido"


LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def endereco_para_maquinas(request: Request) -> str | None:
    """O endereço do Portal que outra máquina alcança, para o comando de inscrição.

    Com o Portal aberto por ``localhost``, o endereço do navegador não serve na outra máquina (lá, localhost é ela
    mesma): vai o IP desta máquina na rede, com o mesmo esquema e porta. Aberto por nome ou IP, ``None``: o endereço
    do navegador já é o certo."""
    if (request.url.hostname or "").lower() not in LOOPBACK:
        return None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # não envia nada: só escolhe a placa da rota padrão
            ip = s.getsockname()[0]
    except OSError:
        return None
    if ip.startswith("127.") or ip == "0.0.0.0":
        return None
    porta = request.url.port
    return f"{request.url.scheme}://{ip}{f':{porta}' if porta else ''}"


@router.post("/automations/{automation_id}/instancias-diretas/codigos", status_code=201)
def gerar_codigo(automation_id: int, request: Request, corpo: dict[str, Any] = Body(default={}),
                 db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Código de uso único, válido por 30 minutos, mostrado uma vez só. Com ``maquina_id``, a
    instância que se inscrever com ele já entra aprovada nessa máquina. ``portal``: o endereço para o comando na
    máquina quando o Portal foi aberto por localhost (senão ``None``)."""
    por = _gestor(db, user)
    if build_access_adapters(db).access.get_automation_category_id(automation_id) is None:
        raise HTTPException(status_code=404, detail="Automação não encontrada.")
    maquina = corpo.get("maquina_id") if isinstance(corpo, dict) else None
    if maquina is not None and not isinstance(maquina, str):
        raise HTTPException(status_code=422, detail="maquina_id: informe o id da máquina.")
    try:
        codigo, expira = GerarCodigoDeInscricao(SqlAlchemyDirectInstanceStore(db), build_governance_adapters(db).audit,
                                                db).execute(automation_id=automation_id, por=por, agora=datetime.now(UTC),
                                                            maquina=maquina or None)
    except TransicaoInvalida as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"codigo": codigo, "expira_em": expira.isoformat(), "maquina_id": maquina or None,
            "portal": endereco_para_maquinas(request)}


@router.get("/automations/{automation_id}/instancias-diretas")
def listar(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _gestor(db, user)
    return {"instancias": SqlAlchemyDirectInstanceStore(db).da_automacao(automation_id)}


@router.get("/instancias-diretas")
def todas(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _gestor(db, user)
    return {"instancias": SqlAlchemyDirectInstanceStore(db).todas()}


@router.post("/instancias-diretas/{instancia_id}/{acao}")
def decidir(instancia_id: str, acao: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """``aprovar`` (com ``maquina_id``), ``quarentena`` ou ``revogar``."""
    por = _gestor(db, user)
    try:
        return DecidirInstancia(SqlAlchemyDirectInstanceStore(db), build_governance_adapters(db).audit, db).execute(
            instancia_id=instancia_id, acao=acao, por=por, agora=datetime.now(UTC), maquina=corpo.get("maquina_id"))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TransicaoInvalida as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/maquinas")
def listar_maquinas(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _gestor(db, user)
    return {"maquinas": SqlAlchemyMachineStore(db).listar()}


def _campos(corpo: dict[str, Any], tipo_atual: str | None = None) -> dict[str, Any]:
    try:
        return campos_da_maquina({k: corpo[k] for k in CAMPOS if k in corpo}, tipo_atual=tipo_atual)
    except CampoDaMaquinaInvalido as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _nome(corpo: dict[str, Any]) -> str:
    nome = str(corpo.get("nome") or "").strip()
    if not 2 <= len(nome) <= 120:
        raise HTTPException(status_code=422, detail="Informe o nome da máquina (2 a 120 caracteres).")
    return nome


@router.post("/maquinas", status_code=201)
def cadastrar_maquina(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                      user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Máquina sem Agent (ADR-019): o administrador cadastra e depois aprova instâncias nela.
    ``tipo`` (padrão ``dedicada``), ``horario_da_pessoa`` e ``simultaneas_segundo_plano`` opcionais."""
    por = _gestor(db, user)
    nome = _nome(corpo)
    campos = _campos(corpo, tipo_atual="dedicada")
    maquinas = SqlAlchemyMachineStore(db)
    if maquinas.nome_em_uso(nome):
        raise HTTPException(status_code=409, detail="Já existe uma máquina com esse nome.")
    machine_id = f"mch_{uuid4().hex[:12]}"
    maquina = maquinas.adicionar(machine_id=machine_id, nome=nome, campos=campos)
    build_governance_adapters(db).audit.append(AuditEvent(
        id=f"aud_{uuid4().hex}", actor_type="user", actor_id=por, action="maquina.cadastrada", resource_type="machine",
        resource_id=machine_id, after={"nome": nome, "tipo": maquina.tipo}, occurred_at=datetime.now(UTC)))
    db.commit()
    return SqlAlchemyMachineStore.descrever(maquina)


@router.patch("/maquinas/{machine_id}")
def alterar_maquina(machine_id: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """``{nome?, tipo?, horario_da_pessoa?, simultaneas_segundo_plano?}``. Só o que vier muda."""
    por = _gestor(db, user)
    maquinas = SqlAlchemyMachineStore(db)
    maquina = maquinas.obter(machine_id)
    if maquina is None:
        raise HTTPException(status_code=404, detail="Máquina não encontrada.")
    campos = _campos(corpo, tipo_atual=maquina.tipo)
    if "nome" in corpo:
        nome = _nome(corpo)
        if nome != maquina.name and maquinas.nome_em_uso(nome):
            raise HTTPException(status_code=409, detail="Já existe uma máquina com esse nome.")
        campos["nome"] = nome
    antes = SqlAlchemyMachineStore.descrever(maquina)
    maquinas.ajustar(maquina, campos)
    depois = SqlAlchemyMachineStore.descrever(maquina)
    build_governance_adapters(db).audit.append(AuditEvent(
        id=f"aud_{uuid4().hex}", actor_type="user", actor_id=por, action="maquina.alterada", resource_type="machine",
        resource_id=machine_id, before={k: antes[k] for k in ("nome", "tipo", "horario_da_pessoa", "simultaneas_segundo_plano")},
        after={k: depois[k] for k in ("nome", "tipo", "horario_da_pessoa", "simultaneas_segundo_plano")},
        occurred_at=datetime.now(UTC)))
    db.commit()
    return depois


def _remover(db: Session) -> RemoverMaquina:
    from modules.fleet.application.use_cases.cadastro_agent import revogar_pela_maquina_apagada
    from modules.fleet.infrastructure.adapters import build_fleet_adapters
    from modules.fleet.infrastructure.repositories.sqlalchemy_agent_cadastro import SqlAlchemyAgentCadastroStore
    from modules.orchestration.infrastructure.repositories.uso_da_maquina import SqlAlchemyUsoDaMaquina
    from modules.telemetry.infrastructure.realtime.postgres import CANAL_AGENT, notificar

    audit = build_governance_adapters(db).audit
    store, commands = SqlAlchemyAgentCadastroStore(db), build_fleet_adapters(db).commands

    def revogar(agent_id: str, por: str | None, agora: datetime) -> None:
        revogar_pela_maquina_apagada(store, commands, audit, agent_id, por=por, agora=agora)

    return RemoverMaquina(SqlAlchemyMachineStore(db), SqlAlchemyUsoDaMaquina(db), audit, db,
                          revogar_agent=revogar, avisar_agent=lambda agent_id: notificar(CANAL_AGENT, agent_id))


@router.get("/maquinas/{machine_id}/vinculos")
def vinculos_da_maquina(machine_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """O que depende da máquina: a tela mostra antes de pedir a confirmação para apagar."""
    _gestor(db, user)
    try:
        return _remover(db).vinculos(machine_id)
    except MaquinaNaoEncontrada as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/maquinas/{machine_id}")
def apagar_maquina(machine_id: str, confirmar: bool = Query(default=False), db: Session = Depends(get_db),
                   user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Com vínculos, só com ``confirmar=true`` (409 com a lista); com execução rodando, nunca (409)."""
    por = _gestor(db, user)
    try:
        return _remover(db).execute(por, machine_id, confirmar=confirmar)
    except MaquinaNaoEncontrada as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MaquinaOcupada as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PrecisaConfirmar as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail={"mensagem": str(exc), "vinculos": exc.vinculos}) from exc
