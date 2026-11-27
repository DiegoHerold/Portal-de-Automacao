"""Gateway robusto do Agent (Fase 1, Pacote C).

- ``agent_configurations.revision``: revisão da configuração mandada ao Agent no
  ``agent.configuration.update`` (cresce a cada mudança; o Agent ignora revisão menor que a aplicada).
- ``agent_commands.supersedes``: comando que este substitui (configuração nova no lugar da pendente,
  ``command.supersedes`` no envelope).

Revision ID: a9b0c1d2e3f4
Revises: f8a9b0c1d2e3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a9b0c1d2e3f4"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_configurations", sa.Column("revision", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("agent_commands", sa.Column("supersedes", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_commands", "supersedes")
    op.drop_column("agent_configurations", "revision")
