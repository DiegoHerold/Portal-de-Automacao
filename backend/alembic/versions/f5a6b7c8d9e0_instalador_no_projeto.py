"""O instalador do Agent vem no projeto (30/11/2026): sai a tabela de envio.

O ``BiasonAgentSetup.exe`` fica em ``agent/instalador/`` (montado por ``agent/build/montar.ps1``) e o Portal
só oferece para baixar. A tabela ``agent_instaladores`` (envio pelo Portal) durou umas horas e sai.

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f5a6b7c8d9e0"
down_revision = "e4f5a6b7c8d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("agent_instaladores")


def downgrade() -> None:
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
