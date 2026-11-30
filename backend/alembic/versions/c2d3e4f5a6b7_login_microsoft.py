"""Login com conta Microsoft (Entra ID), Fase 2 do Agent novo (27/11/2026).

- ``users.microsoft_tenant_id``, ``microsoft_object_id`` e ``microsoft_ligado_em``: a conta
  Microsoft ligada pela própria pessoa (Configurações), pelo par (tid, oid) do Entra, nunca pelo
  e-mail. O par é único no Portal; ou as três colunas estão preenchidas, ou nenhuma.
- ``acesso_microsoft_fluxos``: o login (ou "ligar a conta") em andamento. Vence em 10 minutos e
  vale uma vez. ``state`` e o cookie do navegador que começou ficam só como HMAC; o nonce e o
  verificador PKCE são apagados ao voltar da Microsoft.
- ``acesso_microsoft_trocas``: o código de troca que a tela troca pela sessão do Portal. Vale
  60 segundos e uma vez; só o HMAC fica guardado.

Revision ID: c2d3e4f5a6b7
Revises: b0c1d2e3f4a5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c2d3e4f5a6b7"
down_revision = "b0c1d2e3f4a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("microsoft_tenant_id", sa.String(36), nullable=True))
    op.add_column("users", sa.Column("microsoft_object_id", sa.String(36), nullable=True))
    op.add_column("users", sa.Column("microsoft_ligado_em", sa.DateTime(timezone=True), nullable=True))
    op.create_index("uq_users_conta_microsoft", "users", ["microsoft_tenant_id", "microsoft_object_id"], unique=True)
    op.create_check_constraint(
        "ck_users_conta_microsoft_completa", "users",
        "(microsoft_tenant_id IS NULL AND microsoft_object_id IS NULL AND microsoft_ligado_em IS NULL) OR "
        "(microsoft_tenant_id IS NOT NULL AND microsoft_object_id IS NOT NULL AND microsoft_ligado_em IS NOT NULL)")

    op.create_table(
        "acesso_microsoft_fluxos",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("state_hash", sa.String(80), nullable=False),
        sa.Column("vinculo_hash", sa.String(80), nullable=False),
        sa.Column("nonce", sa.String(200)),
        sa.Column("code_verifier", sa.String(200)),
        sa.Column("finalidade", sa.String(10), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("destino", sa.String(500)),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("usado_em", sa.DateTime(timezone=True)),
        sa.Column("ip", sa.String(80)),
        sa.CheckConstraint("finalidade IN ('entrar', 'ligar')", name="ck_acesso_microsoft_fluxos_finalidade"),
        sa.CheckConstraint("finalidade <> 'ligar' OR user_id IS NOT NULL", name="ck_acesso_microsoft_fluxos_ligar_tem_pessoa"),
    )
    op.create_index("ix_acesso_microsoft_fluxos_state", "acesso_microsoft_fluxos", ["state_hash"], unique=True)
    op.create_index("ix_acesso_microsoft_fluxos_expira", "acesso_microsoft_fluxos", ["expira_em"])

    op.create_table(
        "acesso_microsoft_trocas",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("hash", sa.String(80), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("destino", sa.String(500)),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("usado_em", sa.DateTime(timezone=True)),
        sa.Column("ip", sa.String(80)),
    )
    op.create_index("ix_acesso_microsoft_trocas_hash", "acesso_microsoft_trocas", ["hash"], unique=True)
    op.create_index("ix_acesso_microsoft_trocas_usuario", "acesso_microsoft_trocas", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_acesso_microsoft_trocas_usuario", table_name="acesso_microsoft_trocas")
    op.drop_index("ix_acesso_microsoft_trocas_hash", table_name="acesso_microsoft_trocas")
    op.drop_table("acesso_microsoft_trocas")
    op.drop_index("ix_acesso_microsoft_fluxos_expira", table_name="acesso_microsoft_fluxos")
    op.drop_index("ix_acesso_microsoft_fluxos_state", table_name="acesso_microsoft_fluxos")
    op.drop_table("acesso_microsoft_fluxos")
    op.drop_constraint("ck_users_conta_microsoft_completa", "users", type_="check")
    op.drop_index("uq_users_conta_microsoft", table_name="users")
    op.drop_column("users", "microsoft_ligado_em")
    op.drop_column("users", "microsoft_object_id")
    op.drop_column("users", "microsoft_tenant_id")
