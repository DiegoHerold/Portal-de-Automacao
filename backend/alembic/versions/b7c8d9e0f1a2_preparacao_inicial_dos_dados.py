"""Preparação inicial dos dados (12/12/2026; ADR-073).

A escolha feita antes de a versão chegar à máquina (no assistente de publicação ou na aba Dados): qual máquina fica
com os dados e como prepará-los (banco vazio, adotar o que já está lá, importar um dump que está na máquina ou
restaurar um backup). Quando a versão fica instalada nessa máquina, o Portal inicia a operação de sempre e limpa a
escolha: nunca roda de novo numa atualização.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b7c8d9e0f1a2"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conjuntos_de_dados", sa.Column("preparacao", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("conjuntos_de_dados", "preparacao")
