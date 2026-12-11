"""Requisitos da automação (Agent 0.5.0, 10/12/2026).

- ``automation_versions.requisitos``: a análise do pacote (variáveis de ambiente e segredos que a automação usa,
  ``biason-requisitos/1``), feita quando o pacote foi preparado para publicar. Nula nas versões de antes.
- ``requisitos_de_automacao``: o que a pessoa decidiu sobre a análise (usar ou não uma variável ou segredo opcional,
  variáveis acrescentadas à mão). Os valores ficam no cofre (Segredos), nunca aqui.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d1e2f3a4b5c6"
down_revision = "ce3f4a5b6c7d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("automation_versions", sa.Column("requisitos", postgresql.JSONB(), nullable=True))
    op.create_table(
        "requisitos_de_automacao",
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("decisoes", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("requisitos_de_automacao")
    op.drop_column("automation_versions", "requisitos")
