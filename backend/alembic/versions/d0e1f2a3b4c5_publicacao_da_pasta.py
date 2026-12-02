"""Publicação de pasta local assinada (Fase 5c do Agent, 01/12/2026).

A pasta local assinada na janela da máquina (tipo ``pasta`` do ``contracts/release/v1``) não tem pacote: o código fica
na pasta da máquina e o manifesto lista cada arquivo. A publicação passa a aceitar ``package_id`` nulo.

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("catalogo_publicacoes", "package_id", existing_type=sa.String(length=36), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM catalogo_publicacoes WHERE package_id IS NULL")
    op.alter_column("catalogo_publicacoes", "package_id", existing_type=sa.String(length=36), nullable=False)
