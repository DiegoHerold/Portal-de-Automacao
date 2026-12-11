"""Dados das automações (Agent 0.5.0, 11/12/2026; ADR-071).

Só o registro administrativo: o conjunto de dados de cada automação (identidade, tecnologia, estrutura, política de
backup), o papel de cada máquina (uma só principal), as operações coordenadas (passos e resultados) e os backups (local,
tamanho e hash). Nenhum conteúdo de banco, dump ou backup.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def _json(nome: str, padrao: str = "'{}'::jsonb") -> sa.Column:
    return sa.Column(nome, postgresql.JSONB(), nullable=False, server_default=sa.text(padrao))


def _quando(nome: str, obrigatorio: bool = False) -> sa.Column:
    if obrigatorio:
        return sa.Column(nome, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
    return sa.Column(nome, sa.DateTime(timezone=True), nullable=True)


def upgrade() -> None:
    op.create_table(
        "conjuntos_de_dados",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), nullable=False,
                  unique=True),
        sa.Column("chave", sa.String(80), nullable=False),
        sa.Column("identidade", sa.String(36), nullable=False, unique=True),
        sa.Column("tipo", sa.String(30), nullable=False),
        sa.Column("tecnologia", sa.String(20), nullable=True),
        sa.Column("estrutura", sa.Integer(), nullable=True),
        _json("declaracao"),
        _json("conexao"),
        _json("politica_de_backup"),
        _quando("proximo_backup_em"),
        _quando("criado_em", True),
        _quando("atualizado_em", True),
    )
    op.create_table(
        "maquinas_do_conjunto",
        sa.Column("conjunto_id", sa.String(40), sa.ForeignKey("conjuntos_de_dados.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("papel", sa.String(20), nullable=False),
        sa.Column("identidade", sa.String(36), nullable=False),
        sa.Column("bloqueio", sa.String(20), nullable=True),
        sa.Column("identidade_lida", sa.String(36), nullable=True),
        sa.Column("estrutura", sa.Integer(), nullable=True),
        sa.Column("dados_presentes", sa.Boolean(), nullable=True),
        sa.Column("validacao", sa.String(20), nullable=True),
        sa.Column("validacao_codigo", sa.String(64), nullable=True),
        sa.Column("validacao_detalhe", sa.Text(), nullable=True),
        _quando("validado_em"),
        _quando("atualizado_em", True),
    )
    op.create_index("uq_conjunto_uma_principal", "maquinas_do_conjunto", ["conjunto_id"], unique=True,
                    postgresql_where=sa.text("papel = 'principal'"))
    op.create_table(
        "operacoes_de_dados",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("conjunto_id", sa.String(40), sa.ForeignKey("conjuntos_de_dados.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("tipo", sa.String(30), nullable=False),
        sa.Column("exclusiva", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("estado", sa.String(20), nullable=False, index=True),
        sa.Column("origem_machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="SET NULL"), nullable=True),
        sa.Column("destino_machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="SET NULL"), nullable=True),
        sa.Column("versao", sa.String(64), nullable=False),
        _json("argumentos"),
        _json("passos", "'[]'::jsonb"),
        sa.Column("token", sa.String(64), nullable=True),
        _quando("token_valido_ate"),
        sa.Column("codigo", sa.String(64), nullable=True),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("pedido_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("automatica", sa.Boolean(), nullable=False, server_default=sa.false()),
        _quando("criada_em", True),
        _quando("atualizada_em", True),
        _quando("terminada_em"),
    )
    op.create_index("uq_conjunto_uma_operacao_exclusiva", "operacoes_de_dados", ["conjunto_id"], unique=True,
                    postgresql_where=sa.text("exclusiva AND estado IN ('em_andamento', 'recuperando')"))
    op.create_table(
        "backups_de_dados",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("conjunto_id", sa.String(40), sa.ForeignKey("conjuntos_de_dados.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="SET NULL"), nullable=True),
        sa.Column("arquivo_id", sa.String(128), nullable=False),
        sa.Column("tipo", sa.String(20), nullable=False),
        sa.Column("local", sa.Text(), nullable=True),
        sa.Column("tamanho", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("tecnologia", sa.String(20), nullable=True),
        sa.Column("estrutura", sa.Integer(), nullable=True),
        sa.Column("identidade", sa.String(36), nullable=True),
        sa.Column("operacao_id", sa.String(40), sa.ForeignKey("operacoes_de_dados.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("validacao", sa.String(20), nullable=True),
        _quando("validado_em"),
        sa.Column("retencao_dias", sa.Integer(), nullable=True),
        _quando("criado_em", True),
        sa.Column("observacao", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("backups_de_dados")
    op.drop_index("uq_conjunto_uma_operacao_exclusiva", table_name="operacoes_de_dados")
    op.drop_table("operacoes_de_dados")
    op.drop_index("uq_conjunto_uma_principal", table_name="maquinas_do_conjunto")
    op.drop_table("maquinas_do_conjunto")
    op.drop_table("conjuntos_de_dados")
