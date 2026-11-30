"""Agent revogado pode ser apagado da tela (30/11/2026, a pedido do usuário).

``agents.apagado_em`` e ``apagado_por``: o Agent some das listas (Agents e Máquinas), mas a linha fica para o
histórico das execuções, a auditoria e para a chave daquela máquina continuar recusada num cadastro novo.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("apagado_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agents", sa.Column("apagado_por", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("agents", "apagado_por")
    op.drop_column("agents", "apagado_em")
