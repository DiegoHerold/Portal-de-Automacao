from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from infrastructure.database import Base


class FleetWorkerRecord(Base):
    __tablename__ = "workers"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    hostname: Mapped[str] = mapped_column(String(120), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    agent_id: Mapped[str | None] = mapped_column(String(80), unique=True, index=True)
    machine_id: Mapped[str | None] = mapped_column(String(120), unique=True, index=True)
    device_token: Mapped[str | None] = mapped_column(Text)
    agent_version: Mapped[str | None] = mapped_column(String(40))
    os: Mapped[str | None] = mapped_column(Text)
    architecture: Mapped[str | None] = mapped_column(String(80))
    capabilities_json: Mapped[list | None] = mapped_column(JSONB)
    last_payload_json: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(30), default="offline", nullable=False)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AutomationWorkerPreferenceRecord(Base):
    __tablename__ = "automation_worker_preferences"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id"), nullable=False, index=True)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id"), nullable=False)
    priority_order: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AgentRecord(Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    worker_id: Mapped[int | None] = mapped_column(ForeignKey("workers.id", ondelete="SET NULL"), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    hostname: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    connectivity_status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    administrative_status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    health_status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    occupancy_status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    current_version: Mapped[str | None] = mapped_column(String(80))
    desired_version: Mapped[str | None] = mapped_column(String(80))
    protocol_version: Mapped[str | None] = mapped_column(String(20))
    local_identity: Mapped[str | None] = mapped_column(String(180), unique=True, index=True)
    machine_fingerprint: Mapped[str | None] = mapped_column(String(180), unique=True, index=True)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    machine_id: Mapped[str | None] = mapped_column(ForeignKey("machines.id"), nullable=True, index=True)
    # Identidade (seção 6 do plano do Agent). Só o cadastro escreve; sem cadastro, revogada (falha fechada).
    public_key: Mapped[str | None] = mapped_column(Text)
    key_sha256: Mapped[str | None] = mapped_column(String(64), unique=True)
    identity_status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="revogada")
    identity_strength: Mapped[str | None] = mapped_column(String(10))  # forte | fraca (TPM declarado)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(120))
    quarantined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    identity_reason: Mapped[str | None] = mapped_column(Text)
    # Revogado e apagado pelo administrador: some das telas; a linha fica (histórico, auditoria e a chave recusada).
    apagado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    apagado_por: Mapped[str | None] = mapped_column(String(120))


class AgentInstanceRecord(Base):
    __tablename__ = "agent_instances"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    process_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    shutdown_reason: Mapped[str | None] = mapped_column(Text)
    agent_version: Mapped[str | None] = mapped_column(String(80))
    negotiated_protocol_version: Mapped[str | None] = mapped_column(String(20))
    connection_id: Mapped[str | None] = mapped_column(String(80), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AgentEnrollmentRequestRecord(Base):
    """Pedido de cadastro de um Agent: chave pública e código de conferência, até a decisão."""

    __tablename__ = "agent_enrollment_requests"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    public_key: Mapped[str] = mapped_column(Text, nullable=False)
    key_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    codigo_conferencia: Mapped[str] = mapped_column(String(11), nullable=False)
    machine_name: Mapped[str] = mapped_column(String(180), nullable=False)
    hostname: Mapped[str] = mapped_column(String(180), nullable=False)
    agent_version: Mapped[str] = mapped_column(String(80), nullable=False)
    has_tpm: Mapped[bool] = mapped_column(Boolean, nullable=False)
    installation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pendente")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(120))
    motivo: Mapped[str | None] = mapped_column(Text)


class AgentChallengeRecord(Base):
    """Desafio de uso único (60 s). Sem FK: o Agent pendente ainda não está em ``agents``."""

    __tablename__ = "agent_challenges"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    agent_instance_id: Mapped[str] = mapped_column(String(80), nullable=False)
    nonce: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentSessionRecord(Base):
    """Sessão de 10 minutos de um Agent aprovado, presa à instância (só o hash do token)."""

    __tablename__ = "agent_sessions"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_instance_id: Mapped[str] = mapped_column(String(80), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo: Mapped[str | None] = mapped_column(Text)


class AgentMachineProfileRecord(Base):
    __tablename__ = "agent_machine_profiles"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_instance_id: Mapped[str] = mapped_column(ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    hostname: Mapped[str] = mapped_column(String(180), nullable=False)
    operating_system: Mapped[str | None] = mapped_column(String(120))
    operating_system_version: Mapped[str | None] = mapped_column(String(120))
    operating_system_build: Mapped[str | None] = mapped_column(String(120))
    architecture: Mapped[str | None] = mapped_column(String(80))
    cpu_model: Mapped[str | None] = mapped_column(Text)
    physical_cores: Mapped[int | None] = mapped_column(Integer)
    logical_processors: Mapped[int | None] = mapped_column(Integer)
    total_memory_mb: Mapped[int | None] = mapped_column(Integer)
    disk_volumes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    network_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    interactive_session_supported: Mapped[bool | None] = mapped_column(Boolean)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class AgentResourceSnapshotRecord(Base):
    __tablename__ = "agent_resource_snapshots"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_instance_id: Mapped[str] = mapped_column(ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    cpu_usage_percentage: Mapped[float | None] = mapped_column(Float)
    memory_total_mb: Mapped[int | None] = mapped_column(Integer)
    memory_available_mb: Mapped[int | None] = mapped_column(Integer)
    memory_usage_percentage: Mapped[float | None] = mapped_column(Float)
    disk_free_mb: Mapped[int | None] = mapped_column(Integer)
    disk_usage_percentage: Mapped[float | None] = mapped_column(Float)
    process_count: Mapped[int | None] = mapped_column(Integer)
    uptime_seconds: Mapped[int | None] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class AgentCapabilityRecord(Base):
    __tablename__ = "agent_capabilities"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_instance_id: Mapped[str] = mapped_column(ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    version: Mapped[str | None] = mapped_column(String(120))
    attributes_json: Mapped[dict] = mapped_column("attributes", JSONB, nullable=False, default=dict)
    source: Mapped[str | None] = mapped_column(String(120))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)


class AgentConfigurationRecord(Base):
    __tablename__ = "agent_configurations"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True)
    heartbeat_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    stale_after_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    offline_after_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    administrator_pool_limits: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    enabled_pools: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    allowlist_capabilities: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    maintenance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    desired_version: Mapped[str | None] = mapped_column(String(80))
    restrictions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Revisão da configuração mandada ao Agent (agent.configuration.update); cresce a cada mudança.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class AgentPoolRecord(Base):
    __tablename__ = "agent_pools"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    pool_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    recommended_total: Mapped[int | None] = mapped_column(Integer)
    administrator_total: Mapped[int | None] = mapped_column(Integer)
    effective_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)


class InteractiveSessionSnapshotRecord(Base):
    __tablename__ = "interactive_session_snapshots"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_instance_id: Mapped[str] = mapped_column(ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    available: Mapped[bool | None] = mapped_column(Boolean)
    locked: Mapped[bool | None] = mapped_column(Boolean)
    user: Mapped[str | None] = mapped_column(String(255))
    session_id: Mapped[str | None] = mapped_column(String(120))
    session_type: Mapped[str | None] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class AgentConnectionRecord(Base):
    __tablename__ = "agent_connections"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_instance_id: Mapped[str] = mapped_column(ForeignKey("agent_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    protocol_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    close_reason: Mapped[str | None] = mapped_column(Text)


class AgentDiagnosticRecord(Base):
    __tablename__ = "agent_diagnostics"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_instance_id: Mapped[str | None] = mapped_column(ForeignKey("agent_instances.id", ondelete="SET NULL"), index=True)
    request_command_id: Mapped[str | None] = mapped_column(ForeignKey("agent_commands.id", ondelete="SET NULL"), index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    summary: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    artifact_id: Mapped[str | None] = mapped_column(String(80))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class MachineRecord(Base):
    """Máquina cadastrada pelo administrador (ADR-019). Pode ter Agent, instâncias diretas ou os dois."""

    __tablename__ = "machines"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)  # único entre as não apagadas (índice parcial)
    hostname: Mapped[str | None] = mapped_column(String(180))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="ativa")  # ativa | inativa | removida
    removida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    pool_capacity: Mapped[dict] = mapped_column(JSONB, nullable=False,
                                                default=lambda: {"interactive": 1, "browser": 1, "background": 2})
    tipo: Mapped[str] = mapped_column(String(20), nullable=False, server_default="dedicada")  # dedicada | pc_funcionario
    # PC de funcionário: quando a pessoa usa a máquina {dias: [1..7], inicio: "HH:MM", fim: "HH:MM"}.
    horario_da_pessoa: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Anel de atualização do Portal Biason (Fase 4): piloto recebe a versão nova primeiro.
    anel: Mapped[str] = mapped_column(String(20), nullable=False, server_default="estavel")
    # Fase 3 (09/12/2026): para achar e filtrar na distribuição. Grupo é texto livre; ambiente, producao | homologacao.
    grupo: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ambiente: Mapped[str] = mapped_column(String(20), nullable=False, server_default="producao")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class InventarioDeMaquinaRecord(Base):
    """O último ``agent.profile.updated`` de cada máquina (Fase 3), como veio: sistema, discos e o bloco
    ``inventario`` (programas, runtimes, navegadores, drivers, serviços, automações preparadas)."""

    __tablename__ = "inventarios_de_maquina"

    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    observado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recebido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    perfil: Mapped[dict] = mapped_column(JSONB, nullable=False)


class DistribuicaoRecord(Base):
    """Uma versão publicada e assinada para várias máquinas (Fase 3)."""

    __tablename__ = "distribuicoes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    automation_version_id: Mapped[int] = mapped_column(ForeignKey("automation_versions.id", ondelete="CASCADE"),
                                                       nullable=False, index=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), nullable=False, index=True)
    chave: Mapped[str] = mapped_column(String(120), nullable=False)
    versao: Mapped[str] = mapped_column(String(64), nullable=False)
    python: Mapped[str | None] = mapped_column(String(20))
    criada_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    cancelada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelada_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # ADR-095: fechada por alguém com pendências resolvidas ou aceitas (a aba Distribuição some).
    encerrada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    encerrada_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class DistribuicaoRascunhoRecord(Base):
    """A distribuição em configuração (ADR-095): a versão, as máquinas escolhidas e a etapa, guardadas a cada mudança
    para retomar de qualquer sessão. Uma por automação: duas pessoas não configuram duas ao mesmo tempo."""

    __tablename__ = "distribuicao_rascunhos"

    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True)
    automation_version_id: Mapped[int] = mapped_column(ForeignKey("automation_versions.id", ondelete="CASCADE"),
                                                       nullable=False)
    maquinas: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    filtros: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    etapa: Mapped[str] = mapped_column(String(20), nullable=False, default="escolha")
    criado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    atualizado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DistribuicaoMaquinaRecord(Base):
    """A implantação de uma versão numa máquina, dentro de uma distribuição (estados em ``domain/distribuicao.py``)."""

    __tablename__ = "distribuicao_maquinas"
    __table_args__ = (UniqueConstraint("distribuicao_id", "machine_id", name="uq_distribuicao_maquina"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    distribuicao_id: Mapped[str] = mapped_column(ForeignKey("distribuicoes.id", ondelete="CASCADE"), nullable=False)
    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), nullable=False)
    classe_na_previa: Mapped[str | None] = mapped_column(String(30))
    estado: Mapped[str] = mapped_column(String(30), nullable=False)
    progresso: Mapped[int | None] = mapped_column(Integer)
    # Fase 4: a etapa da implantação no último andamento da máquina (diagnostico ... disponivel).
    etapa: Mapped[str | None] = mapped_column(String(20))
    motivos: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    erro_codigo: Mapped[str | None] = mapped_column(String(80))
    erro: Mapped[str | None] = mapped_column(Text)
    historico: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # A revisão do estado desejado que levou a versão (o andamento de revisão anterior não vale para a linha).
    revisao_enviada: Mapped[int | None] = mapped_column(Integer)
    na_fila_desde: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    iniciado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terminado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImplantacaoDeMaquinaRecord(Base):
    """O último ``agent.implantacao.relatorio`` de cada máquina, chave e versão (Fase 4): as dez etapas e os testes de
    prontidão, como vieram do Agent (conferidos pelo contrato)."""

    __tablename__ = "implantacoes_de_maquina"

    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True)
    chave: Mapped[str] = mapped_column(String(120), primary_key=True)
    versao: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    revisao: Mapped[int] = mapped_column(Integer, nullable=False)
    situacao: Mapped[str] = mapped_column(String(30), nullable=False)
    relatorio: Mapped[dict] = mapped_column(JSONB, nullable=False)
    iniciada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    atualizada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recebido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentVersaoRecord(Base):
    """Andamento de cada versão do Portal Biason nos anéis (Fase 4). A versão em si fica no projeto
    (``agent/versoes/<versao>/``); aqui só o que o Portal decide: piloto, promoção e pausa."""

    __tablename__ = "agent_versoes"

    versao: Mapped[str] = mapped_column(String(64), primary_key=True)
    vista_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    piloto_desde: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    promovida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    promovida_por: Mapped[str | None] = mapped_column(String(120))
    pausada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pausada_por: Mapped[str | None] = mapped_column(String(120))
    motivo_da_pausa: Mapped[str | None] = mapped_column(Text)


class PreparoDeAutomacaoRecord(Base):
    __tablename__ = "preparos_de_automacao"

    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True)
    automation_version_id: Mapped[int] = mapped_column(
        ForeignKey("automation_versions.id", ondelete="CASCADE"), primary_key=True)
    python: Mapped[str | None] = mapped_column(String(20))


class EstadoDesejadoRecord(Base):
    """Estado desejado de cada máquina (``contracts/desired-state/v1``) e o último andamento que ela contou.
    ``documento`` vai sem ``revision`` e ``issued_at``: é o que se compara para saber se mudou."""

    __tablename__ = "estados_desejados"

    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True)
    revisao: Mapped[int] = mapped_column(Integer, nullable=False)
    documento: Mapped[dict] = mapped_column(JSONB, nullable=False)
    emitido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revisao_aplicada: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    andamento: Mapped[dict | None] = mapped_column(JSONB)
    andamento_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DirectInstanceRecord(Base):
    """Automação + máquina no modo direto. Sempre "não gerenciada" (ADR-018)."""

    __tablename__ = "direct_instances"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id"), nullable=False, index=True)
    machine_id: Mapped[str | None] = mapped_column(ForeignKey("machines.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pendente")
    reported_name: Mapped[str | None] = mapped_column(String(255))
    reported_version: Mapped[str | None] = mapped_column(String(80))
    # Como a automação inicia nesta máquina, lido do automation.yaml da pasta na inscrição. Só para mostrar o comando
    # do "trabalhar": o Portal nunca manda linha de comando para a máquina.
    inicio: Mapped[str | None] = mapped_column(String(500))
    # O que a instância já mandou, para a ligação na tela: a última declaração aceita (entradas, item e o resultado do
    # cadastro) e o teste de conexão que o trabalhar faz ao ligar ({ok, itens: [{nome, ok, detalhe}], versao_sdk}).
    declarada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    declaracao_resumo: Mapped[dict | None] = mapped_column(JSONB)
    verificada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verificacao: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[str | None] = mapped_column(String(120))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    public_key: Mapped[str | None] = mapped_column(Text)
    quarantined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DirectEnrollmentCodeRecord(Base):
    """Código de inscrição de uso único (só o hash)."""

    __tablename__ = "direct_enrollment_codes"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    direct_instance_id: Mapped[str | None] = mapped_column(ForeignKey("direct_instances.id"), nullable=True)
    # Escolhida ao gerar: quem se inscreve com o código já entra aprovado nela.
    machine_id: Mapped[str | None] = mapped_column(ForeignKey("machines.id", ondelete="SET NULL"), nullable=True)


class DirectChallengeRecord(Base):
    __tablename__ = "direct_challenges"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    direct_instance_id: Mapped[str] = mapped_column(ForeignKey("direct_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    nonce: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DirectSessionRecord(Base):
    """Sessão de 10 minutos de uma instância direta (só o hash do token)."""

    __tablename__ = "direct_sessions"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    direct_instance_id: Mapped[str] = mapped_column(ForeignKey("direct_instances.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
