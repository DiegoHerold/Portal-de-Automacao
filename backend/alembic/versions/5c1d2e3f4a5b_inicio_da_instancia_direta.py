"""Como a automação inicia na máquina (modo direto), lido do automation.yaml na inscrição."""

import sqlalchemy as sa
from alembic import op

revision = "5c1d2e3f4a5b"
down_revision = "b76d5a903e2f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("direct_instances", sa.Column("inicio", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("direct_instances", "inicio")
