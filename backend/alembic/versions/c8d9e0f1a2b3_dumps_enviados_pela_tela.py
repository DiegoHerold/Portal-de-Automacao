"""dumps enviados pela tela, cifrados até o restaurar (ADR-075, 15/12/2026)

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-12-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c8d9e0f1a2b3"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dados_envios",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("nome", sa.String(200), nullable=False),
        sa.Column("tamanho", sa.BigInteger(), nullable=False),
        sa.Column("recebido", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("partes", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("chave_cifrada", sa.Text(), nullable=False),
        sa.Column("operacao_id", sa.String(40), sa.ForeignKey("operacoes_de_dados.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("criado_por", sa.Integer(), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("concluido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("baixado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("apagado_em", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_dados_envios_automation_id", "dados_envios", ["automation_id"])
    op.create_index("ix_dados_envios_expira_em", "dados_envios", ["expira_em"])


def downgrade() -> None:
    op.drop_index("ix_dados_envios_expira_em", table_name="dados_envios")
    op.drop_index("ix_dados_envios_automation_id", table_name="dados_envios")
    op.drop_table("dados_envios")
