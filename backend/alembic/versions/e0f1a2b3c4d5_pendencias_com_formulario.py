"""pendências com formulário (ADR-080)

Colunas novas em ``pendencias``: o rascunho das respostas do formulário da automação (quem e quando) e o motivo do
cancelamento. A situação ``cancelada`` usa a coluna de texto que já existe.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "e0f1a2b3c4d5"
down_revision = "d9e0f1a2b3c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pendencias", sa.Column("respostas", JSONB(), nullable=True))
    op.add_column("pendencias", sa.Column("respostas_por", sa.String(120), nullable=True))
    op.add_column("pendencias", sa.Column("respostas_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pendencias", sa.Column("motivo_do_cancelamento", sa.Text(), nullable=True))


def downgrade() -> None:
    for coluna in ("motivo_do_cancelamento", "respostas_em", "respostas_por", "respostas"):
        op.drop_column("pendencias", coluna)
