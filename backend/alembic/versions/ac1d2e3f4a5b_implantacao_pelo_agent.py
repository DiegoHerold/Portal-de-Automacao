"""Implantação pelo Agent (Fase 4 da plataforma de automações, 10/12/2026).

- ``configuracoes_de_automacao`` e ``configuracoes_de_automacao_por_maquina`` (Catalog): a configuração geral de cada
  automação e a de cada máquina, que vale por cima da geral. Só os campos de ``configuracao`` do automation.yaml;
  nunca segredo.
- ``implantacoes_de_maquina`` (Fleet): o último ``agent.implantacao.relatorio`` de cada máquina, chave e versão.
- ``distribuicao_maquinas``: estados ``testando`` e ``aguardando_configuracao`` (o nome passa de 20 caracteres) e a
  ``etapa`` do último andamento.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "ac1d2e3f4a5b"
down_revision = "9b0c1d2e3f4a"
branch_labels = None
depends_on = None

ESTADOS_ANTES = ("na_fila", "enviada", "baixando", "verificando", "preparando", "pronta", "falhou", "nao_atende",
                 "bloqueada", "cancelada")
ESTADOS = ESTADOS_ANTES + ("testando", "aguardando_configuracao")


def _checagem(estados: tuple[str, ...]) -> str:
    return "estado IN (" + ", ".join(f"'{e}'" for e in estados) + ")"


def upgrade() -> None:
    op.create_table(
        "configuracoes_de_automacao",
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("valores", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_table(
        "configuracoes_de_automacao_por_maquina",
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("machine_id", sa.String(length=80), sa.ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("valores", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_configuracoes_por_maquina_maquina", "configuracoes_de_automacao_por_maquina", ["machine_id"])

    op.create_table(
        "implantacoes_de_maquina",
        sa.Column("machine_id", sa.String(length=80), sa.ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("chave", sa.String(length=120), primary_key=True),
        sa.Column("versao", sa.String(length=64), primary_key=True),
        sa.Column("agent_id", sa.String(length=80), sa.ForeignKey("agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("revisao", sa.Integer(), nullable=False),
        sa.Column("situacao", sa.String(length=30), nullable=False),
        sa.Column("relatorio", JSONB(), nullable=False),
        sa.Column("iniciada_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("atualizada_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recebido_em", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_implantacoes_de_maquina_atualizada", "implantacoes_de_maquina", ["machine_id", "atualizada_em"])

    op.drop_constraint("ck_distribuicao_maquinas_estado", "distribuicao_maquinas", type_="check")
    op.alter_column("distribuicao_maquinas", "estado", type_=sa.String(length=30), existing_nullable=False)
    op.create_check_constraint("ck_distribuicao_maquinas_estado", "distribuicao_maquinas", _checagem(ESTADOS))
    op.add_column("distribuicao_maquinas", sa.Column("etapa", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("distribuicao_maquinas", "etapa")
    op.execute("UPDATE distribuicao_maquinas SET estado = 'preparando' WHERE estado = 'testando'")
    op.execute("UPDATE distribuicao_maquinas SET estado = 'falhou', erro_codigo = 'CONFIGURACAO_PENDENTE'"
               " WHERE estado = 'aguardando_configuracao'")
    op.drop_constraint("ck_distribuicao_maquinas_estado", "distribuicao_maquinas", type_="check")
    op.alter_column("distribuicao_maquinas", "estado", type_=sa.String(length=20), existing_nullable=False)
    op.create_check_constraint("ck_distribuicao_maquinas_estado", "distribuicao_maquinas", _checagem(ESTADOS_ANTES))
    op.drop_index("ix_implantacoes_de_maquina_atualizada", table_name="implantacoes_de_maquina")
    op.drop_table("implantacoes_de_maquina")
    op.drop_index("ix_configuracoes_por_maquina_maquina", table_name="configuracoes_de_automacao_por_maquina")
    op.drop_table("configuracoes_de_automacao_por_maquina")
    op.drop_table("configuracoes_de_automacao")
