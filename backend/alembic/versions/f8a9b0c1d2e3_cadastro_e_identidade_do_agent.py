"""Cadastro e identidade do Agent novo (Fase 1, Pacote B, seção 6 do plano do Agent).

- ``agent_enrollment_requests``: o pedido de cadastro da máquina (chave pública ECDSA P-256 e código
  de conferência), pendente até o administrador aprovar ou recusar. Vence em 7 dias. Só um pedido
  pendente por chave.
- ``agents`` ganha a identidade: chave pública, ``identity_status`` (aprovada | quarentena |
  revogada; sem cadastro novo vale ``revogada`` — falha fechada: os Agents de antes ficam como
  histórico), força (forte com TPM declarado, fraca sem) e as datas de cada decisão.
- ``agent_challenges`` (desafio de 60 s, uso único) e ``agent_sessions`` (sessão de 10 min presa à
  instância; só o hash do token).
- ``machines`` ganha ``tipo`` (dedicada | pc_funcionario) e ``horario_da_pessoa``.
- Sai o registro antigo: tabelas ``agent_credentials`` e ``agent_registration_tokens`` e o
  ``workers.device_token`` (zerado).

Revision ID: f8a9b0c1d2e3
Revises: d7e8f9a0b1c2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f8a9b0c1d2e3"
down_revision = "d7e8f9a0b1c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_enrollment_requests",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("agent_id", sa.String(80), nullable=False),
        sa.Column("public_key", sa.Text(), nullable=False),
        sa.Column("key_sha256", sa.String(64), nullable=False),
        sa.Column("codigo_conferencia", sa.String(11), nullable=False),
        sa.Column("machine_name", sa.String(180), nullable=False),
        sa.Column("hostname", sa.String(180), nullable=False),
        sa.Column("agent_version", sa.String(80), nullable=False),
        sa.Column("has_tpm", sa.Boolean(), nullable=False),
        sa.Column("installation_id", sa.String(64), nullable=False),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pendente"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.String(120), nullable=True),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.UniqueConstraint("agent_id", name="uq_agent_enrollment_requests_agent_id"),
        sa.CheckConstraint("status IN ('pendente', 'aprovado', 'recusado', 'vencido')",
                           name="ck_agent_enrollment_requests_status"),
    )
    op.create_index("uq_agent_enrollment_requests_chave_pendente", "agent_enrollment_requests", ["key_sha256"],
                    unique=True, postgresql_where=sa.text("status = 'pendente'"))
    op.create_index("ix_agent_enrollment_requests_ip_created", "agent_enrollment_requests", ["ip", "created_at"])
    op.create_index("ix_agent_enrollment_requests_status", "agent_enrollment_requests", ["status"])

    op.add_column("agents", sa.Column("public_key", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("key_sha256", sa.String(64), nullable=True))
    op.add_column("agents", sa.Column("identity_status", sa.String(20), nullable=False, server_default="revogada"))
    op.add_column("agents", sa.Column("identity_strength", sa.String(10), nullable=True))
    op.add_column("agents", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("approved_by", sa.String(120), nullable=True))
    op.add_column("agents", sa.Column("quarantined_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("identity_reason", sa.Text(), nullable=True))
    op.create_unique_constraint("uq_agents_key_sha256", "agents", ["key_sha256"])
    op.create_check_constraint("ck_agents_identity_status", "agents",
                               "identity_status IN ('aprovada', 'quarentena', 'revogada')")
    op.create_check_constraint("ck_agents_identity_strength", "agents",
                               "identity_strength IS NULL OR identity_strength IN ('forte', 'fraca')")
    # Os Agents de antes (registro por token reg_) viram histórico: nenhum conecta mais.
    op.execute("UPDATE agents SET revoked_at = now(), identity_reason = 'registro_antigo'")

    op.create_table(
        "agent_challenges",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("agent_id", sa.String(80), nullable=False),
        sa.Column("agent_instance_id", sa.String(80), nullable=False),
        sa.Column("nonce", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_challenges_agent_id", "agent_challenges", ["agent_id"])

    op.create_table(
        "agent_sessions",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("agent_id", sa.String(80), sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_instance_id", sa.String(80), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_agent_sessions_token_hash"),
    )
    op.create_index("ix_agent_sessions_agent_instance", "agent_sessions", ["agent_id", "agent_instance_id"])

    op.add_column("machines", sa.Column("tipo", sa.String(20), nullable=False, server_default="dedicada"))
    op.add_column("machines", sa.Column("horario_da_pessoa", JSONB(), nullable=True))
    op.create_check_constraint("ck_machines_tipo", "machines", "tipo IN ('dedicada', 'pc_funcionario')")

    op.drop_table("agent_credentials")
    op.drop_table("agent_registration_tokens")
    op.execute("UPDATE workers SET device_token = NULL WHERE device_token IS NOT NULL")


def downgrade() -> None:
    op.create_table(
        "agent_registration_tokens",
        sa.Column("id", sa.String(length=80), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("used_by_agent_id", sa.String(length=80), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.ForeignKeyConstraint(["used_by_agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uq_agent_registration_token_hash"),
    )
    for column in ["token_hash", "status", "expires_at", "used_by_agent_id"]:
        op.create_index(f"ix_agent_registration_tokens_{column}", "agent_registration_tokens", [column], unique=False)
    op.create_table(
        "agent_credentials",
        sa.Column("id", sa.String(length=80), nullable=False),
        sa.Column("agent_id", sa.String(length=80), nullable=False),
        sa.Column("credential_type", sa.String(length=50), nullable=False),
        sa.Column("public_identifier", sa.String(length=120), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("public_identifier", name="uq_agent_credential_public_identifier"),
    )
    for column in ["agent_id", "public_identifier", "status", "expires_at"]:
        op.create_index(f"ix_agent_credentials_{column}", "agent_credentials", [column], unique=False)

    op.drop_constraint("ck_machines_tipo", "machines", type_="check")
    op.drop_column("machines", "horario_da_pessoa")
    op.drop_column("machines", "tipo")

    op.drop_index("ix_agent_sessions_agent_instance", table_name="agent_sessions")
    op.drop_table("agent_sessions")
    op.drop_index("ix_agent_challenges_agent_id", table_name="agent_challenges")
    op.drop_table("agent_challenges")

    op.drop_constraint("ck_agents_identity_strength", "agents", type_="check")
    op.drop_constraint("ck_agents_identity_status", "agents", type_="check")
    op.drop_constraint("uq_agents_key_sha256", "agents", type_="unique")
    for coluna in ["identity_reason", "revoked_at", "quarantined_at", "approved_by", "approved_at",
                   "identity_strength", "identity_status", "key_sha256", "public_key"]:
        op.drop_column("agents", coluna)

    op.drop_index("ix_agent_enrollment_requests_status", table_name="agent_enrollment_requests")
    op.drop_index("ix_agent_enrollment_requests_ip_created", table_name="agent_enrollment_requests")
    op.drop_index("uq_agent_enrollment_requests_chave_pendente", table_name="agent_enrollment_requests")
    op.drop_table("agent_enrollment_requests")
