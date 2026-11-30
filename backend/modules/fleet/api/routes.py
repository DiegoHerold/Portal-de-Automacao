from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.database import get_db
from modules.access.api.authorization import ensure_permission, precisa
from modules.access.api.dependencies import get_current_user
from modules.fleet.api.schemas import (
    AgentDiagnosticRequest,
    AgentPatchRequest,
    AgentUpdateRequest,
    DisableAgentRequest,
    MaintenanceRequest,
    WorkerResponse,
)
from modules.fleet.application.dto import ActorDTO, AgentDTO
from modules.fleet.application.use_cases import (
    DisableAgent,
    DrainAgent,
    EnableAgent,
    GetAgent,
    GetAgentCapabilities,
    GetAgentCapacity,
    GetAgentHistory,
    GetAgentInstances,
    ListAgents,
    RequestAgentCapabilitiesRefresh,
    RequestAgentDiagnostic,
    RequestAgentUpdate,
    ResumeAgent,
    SetAgentMaintenance,
    UpdateAgentConfiguration,
)
from modules.fleet.domain.errors import AgentNotFoundError, FleetError, MessageValidationError
from modules.fleet.infrastructure.adapters import build_fleet_adapters
from modules.fleet.infrastructure.orm.models import AgentRecord, FleetWorkerRecord
from modules.shared.infrastructure.contracts import validate_document
from modules.telemetry.infrastructure.realtime.postgres import CANAL_AGENT, notificar

router = APIRouter()

# Permissão por papel nas rotas /agents (Agents, na tela). O cadastro (pedidos, aprovar, quarentena,
# revogar) fica em cadastro_agents.py e exige maquinas.gerenciar. A lista também serve à tela Runtimes.
LER_LISTA = [Depends(precisa("agent.read", "runtime.read"))]
LER = [Depends(precisa("agent.read"))]
GERENCIAR = [Depends(precisa("agent.manage"))]
DESLIGAR = [Depends(precisa("agent.disable"))]
DIAGNOSTICAR = [Depends(precisa("agent.diagnose"))]
ATUALIZAR = [Depends(precisa("agent.update"))]


def _avisar_gateway(agent_id: str) -> None:
    """Desligar também derruba a conexão do Agent na hora (o gateway escuta este canal)."""
    notificar(CANAL_AGENT, agent_id)


@router.get("/workers/installer-config")
def installer_config(_user: Any = Depends(get_current_user)) -> dict[str, str]:
    settings = get_settings()
    base = settings.backend_public_url.rstrip("/")
    ws_base = base.replace("https://", "wss://").replace("http://", "ws://")
    return {
        "portal_url": base,
        "central_api_url": f"{base}/api",
        "central_websocket_url": f"{ws_base}/api/v1/agent-gateway/connect",
    }


@router.get("/workers", response_model=list[WorkerResponse])
def list_workers(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> list[WorkerResponse]:
    ensure_permission(db, user, "agent.read")
    adapters = build_fleet_adapters(db)
    agents = adapters.agents.list()
    if not agents:
        agents = [_ensure_agent_for_worker(db, worker) for worker in db.scalars(select(FleetWorkerRecord).order_by(FleetWorkerRecord.name)).all()]
        adapters.transaction.commit()
    return [_worker_response(db, agent) for agent in agents]


@router.get("/workers/{worker_id}", response_model=WorkerResponse)
def get_worker(worker_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> WorkerResponse:
    ensure_permission(db, user, "agent.read")
    agent = _get_agent_by_worker_id(db, worker_id)
    return _worker_response(db, agent)


@router.delete("/workers/{worker_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_worker(worker_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> None:
    ensure_permission(db, user, "agent.disable")
    adapters = build_fleet_adapters(db)
    agent = _get_agent_by_worker_id(db, worker_id)
    DisableAgent(adapters.agents, adapters.audit, adapters.outbox, adapters.transaction, avisar=_avisar_gateway).execute(
        agent.id,
        actor=_actor(user),
        reason="disabled through /workers compatibility API",
    )


@router.get("/agents", dependencies=LER_LISTA)
def list_agents(db: Session = Depends(get_db), _user: Any = Depends(get_current_user)) -> list[dict[str, Any]]:
    adapters = build_fleet_adapters(db)
    return [_json(agent) for agent in ListAgents(adapters.agents).execute()]


@router.get("/agents/{agent_id}", dependencies=LER)
def get_agent(agent_id: str, db: Session = Depends(get_db), _user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    if db.scalar(select(AgentRecord.apagado_em).where(AgentRecord.id == agent_id)) is not None:
        raise HTTPException(status_code=404, detail="Agent not found.")  # revogado e apagado da tela
    try:
        dados = _json(GetAgent(adapters.agents).execute(agent_id))
    except FleetError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {**dados, "identidade": _identidade_do_agent(db, agent_id)}


def _identidade_do_agent(db: Session, agent_id: str) -> dict[str, Any]:
    """Quando foi aprovado, o motivo da última mudança (quarentena, revogação, máquina apagada) e o nome
    da máquina, para o detalhe do Agent não depender de quem pode ver a tela Máquinas. Quem aprovou
    fica na Auditoria."""
    from modules.fleet.infrastructure.orm.models import AgentRecord, MachineRecord

    linha = db.execute(
        select(AgentRecord.approved_at, AgentRecord.quarantined_at, AgentRecord.revoked_at,
               AgentRecord.identity_reason, MachineRecord.name, MachineRecord.id.label("maquina_id"))
        .outerjoin(MachineRecord, MachineRecord.id == AgentRecord.machine_id)
        .where(AgentRecord.id == agent_id)).one()
    def iso(valor: datetime | None) -> str | None:
        return valor.isoformat() if valor else None
    return {"aprovado_em": iso(linha.approved_at), "em_quarentena_desde": iso(linha.quarantined_at),
            "revogado_em": iso(linha.revoked_at), "motivo": linha.identity_reason, "maquina_nome": linha.name,
            "maquina_id": linha.maquina_id}


@router.patch("/agents/{agent_id}", dependencies=GERENCIAR)
def patch_agent(
    agent_id: str,
    payload: AgentPatchRequest,
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    if payload.configuration is not None or payload.desired_version is not None:
        config_payload = payload.configuration.model_dump(exclude_none=True) if payload.configuration else {}
        if payload.desired_version:
            config_payload["desired_version"] = payload.desired_version
        try:
            result = UpdateAgentConfiguration(adapters.agents, adapters.configurations, adapters.commands, adapters.audit,
                                              adapters.outbox, adapters.transaction, conferir=validate_document).execute(
                agent_id, _actor(user), config_payload)
        except AgentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MessageValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return _json(result)
    if payload.name:
        agent = adapters.agents.get(agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="Agent not found.")
        saved = adapters.agents.save(agent.__class__(**{**asdict(agent), "name": payload.name, "updated_at": datetime.now(UTC)}))
        adapters.transaction.commit()
        return _json(saved)
    return get_agent(agent_id, db, user)


@router.post("/agents/{agent_id}/enable", dependencies=GERENCIAR)
def enable_agent(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    return _json(EnableAgent(adapters.agents, adapters.audit, adapters.outbox, adapters.transaction).execute(agent_id, _actor(user)))


@router.post("/agents/{agent_id}/disable", dependencies=DESLIGAR)
def disable_agent(agent_id: str, payload: DisableAgentRequest = Body(default_factory=DisableAgentRequest), db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    return _json(DisableAgent(adapters.agents, adapters.audit, adapters.outbox, adapters.transaction, avisar=_avisar_gateway).execute(agent_id, _actor(user), payload.reason))


@router.post("/agents/{agent_id}/drain", dependencies=GERENCIAR)
def drain_agent(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    return _json(DrainAgent(adapters.agents, adapters.audit, adapters.outbox, adapters.transaction).execute(agent_id, _actor(user)))


@router.post("/agents/{agent_id}/resume", dependencies=GERENCIAR)
def resume_agent(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    return _json(ResumeAgent(adapters.agents, adapters.audit, adapters.outbox, adapters.transaction).execute(agent_id, _actor(user)))


@router.post("/agents/{agent_id}/maintenance", dependencies=GERENCIAR)
def maintenance_agent(agent_id: str, payload: MaintenanceRequest, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    return _json(SetAgentMaintenance(adapters.agents, adapters.configurations, adapters.audit, adapters.outbox, adapters.transaction).execute(agent_id, _actor(user), payload.enabled))


@router.post("/agents/{agent_id}/diagnostics", dependencies=DIAGNOSTICAR)
def request_diagnostics(agent_id: str, payload: AgentDiagnosticRequest = Body(default_factory=AgentDiagnosticRequest), db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """O diagnóstico é fixo no Agent (regra S3): só um motivo curto vai junto, nunca payload livre."""
    adapters = build_fleet_adapters(db)
    try:
        return _json(RequestAgentDiagnostic(adapters.agents, adapters.commands, adapters.diagnostics, adapters.audit, adapters.outbox, adapters.transaction).execute(agent_id, _actor(user), payload.reason))
    except AgentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MessageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/agents/{agent_id}/capabilities/refresh", dependencies=DIAGNOSTICAR)
def request_capability_refresh(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    try:
        return _json(RequestAgentCapabilitiesRefresh(adapters.agents, adapters.commands, adapters.audit, adapters.outbox, adapters.transaction).execute(agent_id, _actor(user)))
    except AgentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/agents/{agent_id}/update", dependencies=ATUALIZAR)
def request_update(agent_id: str, payload: AgentUpdateRequest, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    try:
        return _json(RequestAgentUpdate(adapters.agents, adapters.commands, adapters.audit, adapters.outbox, adapters.transaction,
                                        conferir=validate_document).execute(agent_id, _actor(user), payload.desired_version))
    except AgentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MessageValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/agents/{agent_id}/instances", dependencies=LER)
def list_agent_instances(agent_id: str, db: Session = Depends(get_db), _user: Any = Depends(get_current_user)) -> list[dict[str, Any]]:
    adapters = build_fleet_adapters(db)
    return [_json(item) for item in GetAgentInstances(adapters.instances).execute(agent_id)]


@router.get("/agents/{agent_id}/capabilities", dependencies=LER)
def list_agent_capabilities(agent_id: str, db: Session = Depends(get_db), _user: Any = Depends(get_current_user)) -> list[dict[str, Any]]:
    adapters = build_fleet_adapters(db)
    return [_json(item) for item in GetAgentCapabilities(adapters.capabilities).execute(agent_id)]


@router.get("/agents/{agent_id}/capacity", dependencies=LER)
def get_agent_capacity(agent_id: str, db: Session = Depends(get_db), _user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    return _json(GetAgentCapacity(adapters.pools, adapters.snapshots).execute(agent_id))


@router.get("/agents/{agent_id}/history", dependencies=LER)
def get_agent_history(agent_id: str, db: Session = Depends(get_db), _user: Any = Depends(get_current_user)) -> dict[str, Any]:
    adapters = build_fleet_adapters(db)
    history = GetAgentHistory(adapters.instances).execute(agent_id)
    history["diagnostics"] = adapters.diagnostics.list_for_agent(agent_id)
    return _json(history)


def _actor(user: Any) -> ActorDTO:
    return ActorDTO(actor_type="user", actor_id=str(user.id))


def _get_agent_by_worker_id(db: Session, worker_id: int) -> AgentDTO:
    adapters = build_fleet_adapters(db)
    agent = adapters.agents.get_by_worker_id(worker_id)
    if agent is not None:
        return agent
    worker = db.get(FleetWorkerRecord, worker_id)
    if worker is None:
        raise HTTPException(status_code=404, detail="Worker not found.")
    created = _ensure_agent_for_worker(db, worker)
    adapters.transaction.commit()
    return created


def _ensure_agent_for_worker(db: Session, worker: FleetWorkerRecord) -> AgentDTO:
    adapters = build_fleet_adapters(db)
    existing = adapters.agents.get(worker.agent_id) if worker.agent_id else None
    if existing is not None:
        return existing
    now = datetime.now(UTC)
    agent_id = worker.agent_id or f"agt_worker_{worker.id}"
    if not worker.agent_id:
        worker.agent_id = agent_id
        db.add(worker)
        db.flush()
    return adapters.agents.add(
        AgentDTO(
            id=agent_id,
            worker_id=worker.id,
            name=worker.name,
            hostname=worker.hostname,
            enabled=worker.is_active,
            connectivity_status=_compat_connectivity(worker.status),
            administrative_status="enabled" if worker.is_active and worker.status != "disabled" else "disabled",
            health_status="healthy",
            occupancy_status="busy" if worker.status == "busy" else "idle",
            current_version=worker.agent_version,
            desired_version=None,
            protocol_version=None,
            created_at=getattr(worker, "created_at", None) or now,
            updated_at=getattr(worker, "updated_at", None) or now,
            last_seen_at=worker.last_heartbeat_at,
            disabled_at=None if worker.is_active else now,
            local_identity=worker.machine_id,
            machine_fingerprint=worker.machine_id,
        )
    )


def _worker_response(db: Session, agent: AgentDTO) -> WorkerResponse:
    worker_id = agent.worker_id
    if worker_id is None:
        adapters = build_fleet_adapters(db)
        saved = adapters.agents.save(agent)
        db.flush()
        worker_id = saved.worker_id
        agent = saved
    pools_total = sum((pool.get("effective_total") or 0) for pool in agent.pools.values())
    pools_used = sum((pool.get("used") or 0) for pool in agent.pools.values())
    return WorkerResponse(
        id=worker_id or 0,
        name=agent.name,
        hostname=agent.hostname,
        ip_address=None,
        agent_id=agent.id,
        machine_id=agent.local_identity,
        agent_version=agent.current_version,
        os=None,
        architecture=None,
        capabilities_json=[],
        last_payload_json={
            "agent": {
                "connectivity_status": agent.connectivity_status,
                "administrative_status": agent.administrative_status,
                "health_status": agent.health_status,
                "occupancy_status": agent.occupancy_status,
                "interactive_session": agent.interactive_session,
                "pools": agent.pools,
            }
        },
        status=agent.connectivity_status,
        connectivity_status=agent.connectivity_status,
        administrative_status=agent.administrative_status,
        health_status=agent.health_status,
        occupancy_status=agent.occupancy_status,
        desired_version=agent.desired_version,
        cpu_percentage=agent.cpu_percentage,
        memory_percentage=agent.memory_percentage,
        disk_free_mb=agent.disk_free_mb,
        interactive_session=agent.interactive_session,
        pools=agent.pools,
        alerts=agent.alerts,
        max_concurrency=max(1, pools_total or _legacy_worker_max(db, agent.worker_id)),
        last_heartbeat_at=agent.last_seen_at.isoformat() if agent.last_seen_at else None,
        is_active=agent.enabled and agent.administrative_status != "disabled",
        active_jobs=pools_used,
    )


def _legacy_worker_max(db: Session, worker_id: int | None) -> int:
    if worker_id is None:
        return 1
    worker = db.get(FleetWorkerRecord, worker_id)
    return worker.max_concurrency if worker else 1


def _compat_connectivity(value: str | None) -> str:
    if value in {"online", "stale", "disconnected", "offline"}:
        return value
    if value == "busy":
        return "online"
    if value == "disabled":
        return "offline"
    return "offline"


def _json(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _json(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {key: _json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value
