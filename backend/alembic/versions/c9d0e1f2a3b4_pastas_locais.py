"""Pastas locais na janela da máquina (Fase 5b do Agent, 01/12/2026).

``automacoes_locais``: a automação que veio de uma pasta de uma máquina (código sem assinatura). Ela só roda pela
janela daquela máquina, na conta de quem está nela; o Portal nunca a manda rodar. O caminho da pasta fica só na
máquina; aqui, só o nome dela, para mostrar.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automacoes_locais",
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("chave_da_pasta", sa.String(180), nullable=False),
        sa.Column("pasta", sa.String(255), nullable=False),
        sa.Column("registrada_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("registrada_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("machine_id", "chave_da_pasta", name="uq_automacao_local_maquina_chave"),
    )


def downgrade() -> None:
    op.drop_table("automacoes_locais")
