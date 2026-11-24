"""Código de inscrição já com a máquina (Nova automação pelo Portal, Fase 1, 18/11/2026).

- ``direct_enrollment_codes.machine_id``: o administrador escolhe a máquina ao gerar o código; a
  instância que se inscreve com ele já entra aprovada nessa máquina (só no modo direto). Sem
  máquina, continua como antes: fica pendente até alguém aprovar.

Revision ID: d7e8f9a0b1c2
Revises: c5d6e7f8a9b0
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d7e8f9a0b1c2"
down_revision = "c5d6e7f8a9b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("direct_enrollment_codes", sa.Column("machine_id", sa.String(80),
                                                       sa.ForeignKey("machines.id", ondelete="SET NULL"), nullable=True))


def downgrade() -> None:
    op.drop_column("direct_enrollment_codes", "machine_id")
