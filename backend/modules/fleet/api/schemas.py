from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class MaintenanceRequest(BaseModel):
    enabled: bool = True


class DisableAgentRequest(BaseModel):
    reason: str | None = None


class AgentConfigurationPatchRequest(BaseModel):
    heartbeat_interval_seconds: int | None = None
    stale_after_seconds: int | None = None
    offline_after_seconds: int | None = None
    administrator_pool_limits: dict[str, int | None] | None = None
    enabled_pools: list[str] | None = None
    allowlist_capabilities: list[str] | None = None
    maintenance: bool | None = None
    desired_version: str | None = None
    restrictions: dict[str, Any] | None = None


class AgentPatchRequest(BaseModel):
    name: str | None = None
    desired_version: str | None = None
    configuration: AgentConfigurationPatchRequest | None = None


class AgentUpdateRequest(BaseModel):
    desired_version: str


class AgentDiagnosticRequest(BaseModel):
    """Pedido de diagnóstico: só o motivo (vai para o log do Agent). Campos a mais são ignorados."""

    reason: str | None = Field(default=None, max_length=200)


class WorkerFields(BaseModel):
    name: str
    hostname: str
    ip_address: str | None = None
    agent_id: str | None = None
    machine_id: str | None = None
    agent_version: str | None = None
    os: str | None = None
    architecture: str | None = None
    capabilities_json: list | None = None
    last_payload_json: dict | None = None
    status: str = "offline"
    connectivity_status: str | None = None
    administrative_status: str | None = None
    health_status: str | None = None
    occupancy_status: str | None = None
    desired_version: str | None = None
    cpu_percentage: float | None = None
    memory_percentage: float | None = None
    disk_free_mb: int | None = None
    interactive_session: dict | None = None
    pools: dict | None = None
    alerts: list[str] | None = None
    max_concurrency: int = 1
    is_active: bool = True


class WorkerResponse(WorkerFields):
    """Leitura de compatibilidade (/workers). Criar ou alterar Agent por aqui não existe mais:
    o Agent entra só pelo cadastro com aprovação."""

    id: int
    last_heartbeat_at: str | None = None
    active_jobs: int = 0
