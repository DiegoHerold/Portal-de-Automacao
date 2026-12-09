"""Publicação por rascunho (Fase 2 da plataforma de automações, 09/12/2026).

- GitHub por token fine-grained: ``auth_kind = 'token'``, com nome, validade lida do GitHub e a última conferência.
- ``catalogo_rascunhos_de_publicacao``: do GitHub (commit exato) ou de uma pasta local (enviada em partes), com o
  relatório do pacote antes de publicar; vence e é limpo.
- ``automation_packages.conteudo_sha256`` (a identidade do conteúdo, para não guardar duas vezes) e o manifesto de
  publicação (arquivos, hashes, origem e o que ficou fora).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "8a9b0c1d2e3f"
down_revision = "7e4f5a6b7c8d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("github_integrations", sa.Column("nome", sa.String(length=100), nullable=True))
    op.add_column("github_integrations", sa.Column("token_expira_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("github_integrations", sa.Column("validada_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("github_integrations", sa.Column("validacao", sa.String(length=30), nullable=True))
    op.add_column("github_integrations", sa.Column("validacao_mensagem", sa.String(length=300), nullable=True))
    op.drop_constraint("ck_github_integrations_credencial", "github_integrations", type_="check")
    op.create_check_constraint(
        "ck_github_integrations_credencial", "github_integrations",
        "(auth_kind = 'app' AND installation_id IS NOT NULL) "
        "OR (auth_kind IN ('oauth', 'token') AND access_token_encrypted IS NOT NULL)",
    )

    op.create_table(
        "catalogo_rascunhos_de_publicacao",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("origem", sa.String(length=10), nullable=False),
        sa.Column("situacao", sa.String(length=20), nullable=False),
        sa.Column("integration_id", sa.Integer(), sa.ForeignKey("github_integrations.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("repositorio", sa.String(length=300), nullable=True),
        sa.Column("referencia", sa.String(length=255), nullable=True),
        sa.Column("tipo_de_referencia", sa.String(length=10), nullable=True),
        sa.Column("commit_sha", sa.String(length=64), nullable=True),
        sa.Column("nome_da_pasta", sa.String(length=255), nullable=True),
        sa.Column("chave", sa.String(length=160), nullable=True),
        sa.Column("versao", sa.String(length=60), nullable=True),
        sa.Column("plano", JSONB(), nullable=True),
        sa.Column("arquivos", JSONB(), nullable=True),
        sa.Column("envio_tamanho", sa.BigInteger(), nullable=True),
        sa.Column("envio_sha256", sa.String(length=64), nullable=True),
        sa.Column("envio_recebido", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("pacote_sha256", sa.String(length=64), nullable=True),
        sa.Column("pacote_tamanho", sa.BigInteger(), nullable=True),
        sa.Column("conteudo_sha256", sa.String(length=64), nullable=True),
        sa.Column("automation_version_id", sa.Integer(), sa.ForeignKey("automation_versions.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("criado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rascunhos_de_publicacao_criado_em", "catalogo_rascunhos_de_publicacao", ["criado_em"])

    op.add_column("automation_packages", sa.Column("conteudo_sha256", sa.String(length=64), nullable=True))
    op.add_column("automation_packages", sa.Column("manifesto_de_publicacao", JSONB(), nullable=True))
    op.create_index("ix_automation_packages_conteudo_sha256", "automation_packages", ["conteudo_sha256"])


def downgrade() -> None:
    op.drop_index("ix_automation_packages_conteudo_sha256", table_name="automation_packages")
    op.drop_column("automation_packages", "manifesto_de_publicacao")
    op.drop_column("automation_packages", "conteudo_sha256")
    op.drop_index("ix_rascunhos_de_publicacao_criado_em", table_name="catalogo_rascunhos_de_publicacao")
    op.drop_table("catalogo_rascunhos_de_publicacao")
    op.execute("DELETE FROM github_integrations WHERE auth_kind = 'token'")
    op.drop_constraint("ck_github_integrations_credencial", "github_integrations", type_="check")
    op.create_check_constraint(
        "ck_github_integrations_credencial", "github_integrations",
        "(auth_kind = 'app' AND installation_id IS NOT NULL) OR (auth_kind = 'oauth' AND access_token_encrypted IS NOT NULL)",
    )
    for coluna in ("validacao_mensagem", "validacao", "validada_em", "token_expira_em", "nome"):
        op.drop_column("github_integrations", coluna)
