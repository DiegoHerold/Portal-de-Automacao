"""Publicação assinada pelo Azure Key Vault (Fase 2 do Agent novo, Pacote C2, 27/11/2026).

- ``acesso_microsoft_fluxos`` (Access): o mesmo fluxo do login Microsoft serve à publicação, com as
  finalidades ``publicar`` (assinar uma versão) e ``declarar`` (ler as chaves do Key Vault para o pedido
  de declaração) e a ``referencia`` (o pedido de assinatura que o login confirma). Fora ``entrar``, o
  fluxo sempre tem a pessoa que começou.
- ``automation_versions.assinatura_exigida``: as versões que já existiam ficam "sem assinatura" (falso);
  as novas nascem "aguardando assinatura" (verdadeiro). Só muda o rótulo: nenhuma versão sem assinatura
  válida vai ao Agent.
- ``catalogo_pedidos_de_assinatura``: o que vai ser assinado (manifesto e hash fixos), 10 min, uso único,
  e como terminou (assinada ou recusada, com o motivo). É também o histórico de assinaturas.
- ``catalogo_publicacoes``: o envelope assinado de cada versão (``contracts/release/v1``). A assinatura
  também vai para ``automation_packages.signature``/``signature_algorithm``/``signing_key_id``.
- ``catalogo_declaracoes_de_chaves``: as declarações recebidas (conferidas contra a raiz), com o texto como
  chegou; a vigente é a de maior sequência. ``catalogo_pedidos_de_declaracao``: os pedidos preparados.

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d3e4f5a6b7c8"
down_revision = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("acesso_microsoft_fluxos", sa.Column("referencia", sa.String(80), nullable=True))
    op.drop_constraint("ck_acesso_microsoft_fluxos_finalidade", "acesso_microsoft_fluxos", type_="check")
    op.drop_constraint("ck_acesso_microsoft_fluxos_ligar_tem_pessoa", "acesso_microsoft_fluxos", type_="check")
    op.create_check_constraint("ck_acesso_microsoft_fluxos_finalidade", "acesso_microsoft_fluxos",
                               "finalidade IN ('entrar', 'ligar', 'publicar', 'declarar')")
    op.create_check_constraint("ck_acesso_microsoft_fluxos_ligar_tem_pessoa", "acesso_microsoft_fluxos",
                               "finalidade = 'entrar' OR user_id IS NOT NULL")

    op.add_column("automation_versions", sa.Column("assinatura_exigida", sa.Boolean(), nullable=False,
                                                   server_default=sa.true()))
    op.execute("UPDATE automation_versions SET assinatura_exigida = false")

    op.create_table(
        "catalogo_declaracoes_de_chaves",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("sequencia", sa.Integer(), nullable=False),
        sa.Column("emitida_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valida_ate", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raiz_key_id", sa.String(16), nullable=False),
        sa.Column("documento", sa.Text(), nullable=False),
        sa.Column("documento_sha256", sa.String(64), nullable=False),
        sa.Column("chaves", postgresql.JSONB(), nullable=False),
        sa.Column("enviada_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("enviada_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("sequencia > 0", name="ck_catalogo_declaracoes_sequencia"),
    )
    op.create_index("uq_catalogo_declaracoes_sequencia", "catalogo_declaracoes_de_chaves", ["sequencia"], unique=True)

    op.create_table(
        "catalogo_pedidos_de_declaracao",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("sequencia", sa.Integer(), nullable=False),
        sa.Column("documento", postgresql.JSONB(), nullable=False),
        sa.Column("criado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("conta_microsoft_oid", sa.String(36), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "catalogo_pedidos_de_assinatura",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("automation_version_id", sa.Integer(), sa.ForeignKey("automation_versions.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("manifesto", postgresql.JSONB(), nullable=False),
        sa.Column("manifesto_sha256", sa.String(64), nullable=False),
        sa.Column("criado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("iniciado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("usado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resultado", sa.String(12), nullable=True),
        sa.Column("motivo", sa.String(40), nullable=True),
        sa.Column("codigo", sa.String(40), nullable=True),
        sa.Column("conta_microsoft_oid", sa.String(36), nullable=True),
        sa.Column("ip", sa.String(80), nullable=True),
        sa.CheckConstraint("resultado IS NULL OR resultado IN ('assinada', 'recusada')",
                           name="ck_catalogo_pedidos_de_assinatura_resultado"),
    )
    op.create_index("ix_catalogo_pedidos_de_assinatura_versao", "catalogo_pedidos_de_assinatura", ["automation_version_id"])
    op.create_index("ix_catalogo_pedidos_de_assinatura_criado", "catalogo_pedidos_de_assinatura", ["criado_em"])

    op.create_table(
        "catalogo_publicacoes",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("automation_version_id", sa.Integer(), sa.ForeignKey("automation_versions.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("package_id", sa.String(36), sa.ForeignKey("automation_packages.id"), nullable=False),
        sa.Column("tipo", sa.String(20), nullable=False),
        sa.Column("chave", sa.String(120), nullable=False),
        sa.Column("versao", sa.String(64), nullable=False),
        sa.Column("envelope", postgresql.JSONB(), nullable=False),
        sa.Column("manifesto_sha256", sa.String(64), nullable=False),
        sa.Column("key_id", sa.String(16), nullable=False),
        sa.Column("declaracao_sequencia", sa.Integer(), nullable=False),
        sa.Column("pedido_id", sa.String(40), sa.ForeignKey("catalogo_pedidos_de_assinatura.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("assinada_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("conta_microsoft_oid", sa.String(36), nullable=True),
        sa.Column("assinada_em", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("uq_catalogo_publicacoes_versao", "catalogo_publicacoes", ["automation_version_id"], unique=True)
    op.create_index("ix_catalogo_publicacoes_pacote", "catalogo_publicacoes", ["package_id"])


def downgrade() -> None:
    op.drop_index("ix_catalogo_publicacoes_pacote", table_name="catalogo_publicacoes")
    op.drop_index("uq_catalogo_publicacoes_versao", table_name="catalogo_publicacoes")
    op.drop_table("catalogo_publicacoes")
    op.drop_index("ix_catalogo_pedidos_de_assinatura_criado", table_name="catalogo_pedidos_de_assinatura")
    op.drop_index("ix_catalogo_pedidos_de_assinatura_versao", table_name="catalogo_pedidos_de_assinatura")
    op.drop_table("catalogo_pedidos_de_assinatura")
    op.drop_table("catalogo_pedidos_de_declaracao")
    op.drop_index("uq_catalogo_declaracoes_sequencia", table_name="catalogo_declaracoes_de_chaves")
    op.drop_table("catalogo_declaracoes_de_chaves")
    op.drop_column("automation_versions", "assinatura_exigida")
    op.execute("DELETE FROM acesso_microsoft_fluxos WHERE finalidade IN ('publicar', 'declarar')")
    op.drop_constraint("ck_acesso_microsoft_fluxos_ligar_tem_pessoa", "acesso_microsoft_fluxos", type_="check")
    op.drop_constraint("ck_acesso_microsoft_fluxos_finalidade", "acesso_microsoft_fluxos", type_="check")
    op.create_check_constraint("ck_acesso_microsoft_fluxos_finalidade", "acesso_microsoft_fluxos",
                               "finalidade IN ('entrar', 'ligar')")
    op.create_check_constraint("ck_acesso_microsoft_fluxos_ligar_tem_pessoa", "acesso_microsoft_fluxos",
                               "finalidade <> 'ligar' OR user_id IS NOT NULL")
    op.drop_column("acesso_microsoft_fluxos", "referencia")
