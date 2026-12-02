"""O que a instância direta já mandou: a declaração (entradas e cadastro) e o teste de conexão do trabalhar."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "6d2e3f4a5b6c"
down_revision = "5c1d2e3f4a5b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("direct_instances", sa.Column("declarada_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("direct_instances", sa.Column("declaracao_resumo", postgresql.JSONB(), nullable=True))
    op.add_column("direct_instances", sa.Column("verificada_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("direct_instances", sa.Column("verificacao", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    for coluna in ("verificacao", "verificada_em", "declaracao_resumo", "declarada_em"):
        op.drop_column("direct_instances", coluna)
