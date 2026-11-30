"""O instalador do Agent para baixar em Máquinas (30/11/2026).

- ``agent_instaladores`` (Fleet): o ``BiasonAgentSetup.exe`` de cada versão, enviado por quem gerencia
  Agents. O arquivo fica no armazenamento; aqui, a versão, o tamanho, o SHA-256 e onde ele está. Versão
  enviada não muda (versão única).

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e4f5a6b7c8d9"
down_revision = "d3e4f5a6b7c8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_instaladores",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("versao", sa.String(32), nullable=False, unique=True),
        sa.Column("nome_original", sa.String(255), nullable=False),
        sa.Column("tamanho_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("bucket", sa.String(100), nullable=False),
        sa.Column("chave", sa.String(500), nullable=False),
        sa.Column("enviado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("enviado_por", sa.Integer()),
    )


def downgrade() -> None:
    op.drop_table("agent_instaladores")
