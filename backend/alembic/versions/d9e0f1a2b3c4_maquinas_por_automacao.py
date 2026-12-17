"""máquinas em ordem de preferência por automação e o modo quando a preferencial está indisponível (ADR-079, 17/12/2026)

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-12-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d9e0f1a2b3c4"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "despacho_automacoes",
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("quando_indisponivel", sa.String(20), nullable=False, server_default="proxima"),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("atualizado_por", sa.String(80), nullable=True),
        sa.CheckConstraint("quando_indisponivel IN ('proxima', 'aguardar')", name="ck_despacho_automacoes_modo"),
    )
    op.create_table(
        "despacho_maquinas",
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("ordem", sa.Integer(), nullable=False),
        sa.Column("habilitada", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_despacho_maquinas_maquina", "despacho_maquinas", ["machine_id"])


def downgrade() -> None:
    op.drop_index("ix_despacho_maquinas_maquina", table_name="despacho_maquinas")
    op.drop_table("despacho_maquinas")
    op.drop_table("despacho_automacoes")
