"""GitHub pelo código em github.com/login/device (04/12/2026): conta ligada por OAuth (token cifrado),
o Client ID colado na tela e os pedidos de código (device_code só no servidor, cifrado)."""

import sqlalchemy as sa
from alembic import op

revision = "7e4f5a6b7c8d"
down_revision = "6d2e3f4a5b6c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("github_integrations", sa.Column("auth_kind", sa.String(length=10), nullable=False, server_default="app"))
    op.add_column("github_integrations", sa.Column("access_token_encrypted", sa.Text(), nullable=True))
    op.add_column("github_integrations", sa.Column("token_scopes", sa.String(length=200), nullable=True))
    op.alter_column("github_integrations", "installation_id", existing_type=sa.Integer(), nullable=True)
    op.create_check_constraint(
        "ck_github_integrations_credencial", "github_integrations",
        "(auth_kind = 'app' AND installation_id IS NOT NULL) OR (auth_kind = 'oauth' AND access_token_encrypted IS NOT NULL)",
    )

    op.create_table(
        "github_oauth_config",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_id", sa.String(length=100), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "github_device_flows",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("client_id", sa.String(length=100), nullable=False),
        sa.Column("device_code_encrypted", sa.Text(), nullable=False),
        sa.Column("user_code", sa.String(length=20), nullable=False),
        sa.Column("interval_s", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=20), nullable=True),
        sa.Column("integration_id", sa.Integer(), sa.ForeignKey("github_integrations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("github_device_flows")
    op.drop_table("github_oauth_config")
    op.execute("DELETE FROM github_integrations WHERE auth_kind = 'oauth'")
    op.drop_constraint("ck_github_integrations_credencial", "github_integrations", type_="check")
    op.alter_column("github_integrations", "installation_id", existing_type=sa.Integer(), nullable=False)
    for coluna in ("token_scopes", "access_token_encrypted", "auth_kind"):
        op.drop_column("github_integrations", coluna)
