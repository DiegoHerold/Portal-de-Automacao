"""Automação apagada (10/12/2026).

Apagar uma automação a tira de todas as telas, inclusive das Arquivadas, sem volta. A linha fica, marcada em
``automations.apagada_em``, para o histórico das execuções e a auditoria; a chave e o slug ganham o sufixo
``~apagada-<id>`` (fora do formato de chave válida), para ficarem livres para uma automação nova.
"""

import sqlalchemy as sa
from alembic import op

revision = "ce3f4a5b6c7d"
down_revision = "bd2e3f4a5b6c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("automations", sa.Column("apagada_em", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("automations", "apagada_em")
