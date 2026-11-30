"""O Portal Biason se atualiza sozinho (Fase 4 do Agent, 30/11/2026): anéis, versões e estado desejado.

- ``machines.anel``: ``piloto`` ou ``estavel`` (padrão), o anel de atualização da máquina;
- ``agent_versoes``: o andamento de cada versão do projeto (``agent/versoes/<versao>/``) nos anéis;
- ``estados_desejados``: a revisão do estado desejado de cada máquina e o último andamento que ela contou.

Revision ID: a7b8c9d0e1f2
Revises: f5a6b7c8d9e0
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "a7b8c9d0e1f2"
down_revision = "f5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("machines", sa.Column("anel", sa.String(20), nullable=False, server_default="estavel"))
    op.create_table(
        "agent_versoes",
        sa.Column("versao", sa.String(64), primary_key=True),
        sa.Column("vista_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("piloto_desde", sa.DateTime(timezone=True), nullable=False),
        sa.Column("promovida_em", sa.DateTime(timezone=True)),
        sa.Column("promovida_por", sa.String(120)),
        sa.Column("pausada_em", sa.DateTime(timezone=True)),
        sa.Column("pausada_por", sa.String(120)),
        sa.Column("motivo_da_pausa", sa.Text()),
    )
    op.create_table(
        "estados_desejados",
        sa.Column("machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("revisao", sa.Integer(), nullable=False),
        sa.Column("documento", JSONB(), nullable=False),
        sa.Column("emitido_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revisao_aplicada", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("andamento", JSONB()),
        sa.Column("andamento_em", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("estados_desejados")
    op.drop_table("agent_versoes")
    op.drop_column("machines", "anel")
