"""A pasta da automação no repositório (10/12/2026).

Um repositório pode ter mais de uma automação: ``catalogo_rascunhos_de_publicacao.caminho`` guarda a pasta do
``automation.yaml`` publicada do GitHub (``""`` = a raiz). Rascunho da pasta local fica sem.
"""

import sqlalchemy as sa
from alembic import op

revision = "bd2e3f4a5b6c"
down_revision = "ac1d2e3f4a5b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("catalogo_rascunhos_de_publicacao", sa.Column("caminho", sa.String(length=300), nullable=True))


def downgrade() -> None:
    op.drop_column("catalogo_rascunhos_de_publicacao", "caminho")
