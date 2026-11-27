"""Dono da sessão de upload (Fase 1, Pacote D).

O upload deixa de aceitar quem só sabe o id da sessão: quem abriu é quem envia.

- ``upload_sessions.opened_by_type``: ``agent`` (``artifact.created`` de uma tentativa) ou ``user``
  (pessoa logada, inclusive o upload de pacote do Catalog). As existentes ficam ``user``: nenhum
  Agent consegue mais usar uma sessão aberta antes desta mudança (falha fechada).
- ``upload_sessions.agent_id`` e ``agent_instance_id``: o Agent e a instância que abriram (sem FK:
  a sessão de upload continua quando o Agent é apagado, como o histórico da tentativa).

Revision ID: b0c1d2e3f4a5
Revises: a9b0c1d2e3f4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b0c1d2e3f4a5"
down_revision = "a9b0c1d2e3f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("upload_sessions", sa.Column("opened_by_type", sa.String(10), nullable=False, server_default="user"))
    op.add_column("upload_sessions", sa.Column("agent_id", sa.String(80), nullable=True))
    op.add_column("upload_sessions", sa.Column("agent_instance_id", sa.String(80), nullable=True))
    op.create_check_constraint("ck_upload_sessions_opened_by_type", "upload_sessions",
                               "opened_by_type IN ('agent', 'user')")
    op.create_check_constraint("ck_upload_sessions_agent_owner", "upload_sessions",
                               "opened_by_type <> 'agent' OR (agent_id IS NOT NULL AND agent_instance_id IS NOT NULL)")


def downgrade() -> None:
    op.drop_constraint("ck_upload_sessions_agent_owner", "upload_sessions", type_="check")
    op.drop_constraint("ck_upload_sessions_opened_by_type", "upload_sessions", type_="check")
    op.drop_column("upload_sessions", "agent_instance_id")
    op.drop_column("upload_sessions", "agent_id")
    op.drop_column("upload_sessions", "opened_by_type")
