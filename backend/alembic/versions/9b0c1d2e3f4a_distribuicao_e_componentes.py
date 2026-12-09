"""Distribuição, inventário e catálogo de componentes (Fase 3 da plataforma de automações, 09/12/2026).

- ``machines.grupo`` (texto livre, até 80) e ``machines.ambiente`` (``producao`` | ``homologacao``).
- ``inventarios_de_maquina``: o último ``agent.profile.updated`` de cada máquina (com o bloco ``inventario``).
- ``componentes``: o que as automações pedem em ``requisitos.programas``, com as regras de detecção; semente com o
  Python do Portal e os programas de regra conhecida (Excel, Word, Chrome, Edge, Firefox).
- ``distribuicoes`` e ``distribuicao_maquinas``: uma versão para várias máquinas, cada uma com a sua implantação.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "9b0c1d2e3f4a"
down_revision = "8a9b0c1d2e3f"
branch_labels = None
depends_on = None

ESTADOS = ("na_fila", "enviada", "baixando", "verificando", "preparando", "pronta", "falhou", "nao_atende", "bloqueada",
           "cancelada")


def _componente(chave: str, nome: str, tipo: str, regras: list[dict[str, str]], *, instalacao: str = "manual",
                runtime_chave: str | None = None, descricao: str | None = None) -> dict:
    return {"chave": chave, "nome": nome, "tipo": tipo, "descricao": descricao, "regras": regras,
            "instalacao": instalacao, "runtime_chave": runtime_chave, "sistemas": ["windows"], "arquiteturas": ["x64"]}


SEMENTE = [
    _componente("python", "Python", "runtime", [{"tipo": "runtime", "padrao": "python"}], instalacao="portal",
                runtime_chave="python", descricao="O Python portátil e assinado de Runtimes, que o Portal Biason prepara."),
    _componente("excel", "Microsoft Excel", "programa", [{"tipo": "executavel", "padrao": "excel.exe"}]),
    _componente("word", "Microsoft Word", "programa", [{"tipo": "executavel", "padrao": "winword.exe"}]),
    _componente("chrome", "Google Chrome", "navegador", [{"tipo": "executavel", "padrao": "chrome.exe"}]),
    _componente("edge", "Microsoft Edge", "navegador", [{"tipo": "executavel", "padrao": "msedge.exe"}]),
    _componente("firefox", "Mozilla Firefox", "navegador", [{"tipo": "executavel", "padrao": "firefox.exe"}]),
]


def upgrade() -> None:
    op.add_column("machines", sa.Column("grupo", sa.String(length=80), nullable=True))
    op.add_column("machines", sa.Column("ambiente", sa.String(length=20), nullable=False, server_default="producao"))
    op.create_check_constraint("ck_machines_ambiente", "machines", "ambiente IN ('producao', 'homologacao')")

    op.create_table(
        "inventarios_de_maquina",
        sa.Column("machine_id", sa.String(length=80), sa.ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("agent_id", sa.String(length=80), sa.ForeignKey("agents.id", ondelete="SET NULL"), nullable=True),
        sa.Column("observado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recebido_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("perfil", JSONB(), nullable=False),
    )

    componentes = op.create_table(
        "componentes",
        sa.Column("chave", sa.String(length=120), primary_key=True),
        sa.Column("nome", sa.String(length=120), nullable=False),
        sa.Column("tipo", sa.String(length=20), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("regras", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("instalacao", sa.String(length=10), nullable=False),
        sa.Column("runtime_chave", sa.String(length=120), nullable=True),
        sa.Column("instrucoes", sa.Text(), nullable=True),
        sa.Column("origem_oficial", sa.String(length=300), nullable=True),
        sa.Column("licenca", sa.String(length=120), nullable=True),
        sa.Column("precisa_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("precisa_reiniciar", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("politica_de_atualizacao", sa.String(length=300), nullable=True),
        sa.Column("sistemas", JSONB(), nullable=False, server_default=sa.text("'[\"windows\"]'::jsonb")),
        sa.Column("arquiteturas", JSONB(), nullable=False, server_default=sa.text("'[\"x64\"]'::jsonb")),
        sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("tipo IN ('programa', 'runtime', 'navegador', 'driver', 'servico')", name="ck_componentes_tipo"),
        sa.CheckConstraint("instalacao IN ('portal', 'manual')", name="ck_componentes_instalacao"),
    )
    op.bulk_insert(componentes, SEMENTE)

    op.create_table(
        "distribuicoes",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("automation_version_id", sa.Integer(), sa.ForeignKey("automation_versions.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chave", sa.String(length=120), nullable=False),
        sa.Column("versao", sa.String(length=64), nullable=False),
        sa.Column("python", sa.String(length=20), nullable=True),
        sa.Column("criada_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("criada_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("cancelada_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelada_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_distribuicoes_versao", "distribuicoes", ["automation_version_id"])
    op.create_index("ix_distribuicoes_automacao", "distribuicoes", ["automation_id"])
    op.create_index("ix_distribuicoes_criada_em", "distribuicoes", ["criada_em"])

    op.create_table(
        "distribuicao_maquinas",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("distribuicao_id", sa.String(length=40), sa.ForeignKey("distribuicoes.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("machine_id", sa.String(length=80), sa.ForeignKey("machines.id", ondelete="CASCADE"), nullable=False),
        sa.Column("classe_na_previa", sa.String(length=30), nullable=True),
        sa.Column("estado", sa.String(length=20), nullable=False),
        sa.Column("progresso", sa.Integer(), nullable=True),
        sa.Column("motivos", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("erro_codigo", sa.String(length=80), nullable=True),
        sa.Column("erro", sa.Text(), nullable=True),
        sa.Column("historico", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("revisao_enviada", sa.Integer(), nullable=True),
        sa.Column("na_fila_desde", sa.DateTime(timezone=True), nullable=True),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("iniciado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terminado_em", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("distribuicao_id", "machine_id", name="uq_distribuicao_maquina"),
        sa.CheckConstraint("estado IN (" + ", ".join(f"'{e}'" for e in ESTADOS) + ")", name="ck_distribuicao_maquinas_estado"),
        sa.CheckConstraint("progresso IS NULL OR progresso BETWEEN 0 AND 100", name="ck_distribuicao_maquinas_progresso"),
    )
    op.create_index("ix_distribuicao_maquinas_estado", "distribuicao_maquinas", ["estado", "na_fila_desde"])
    op.create_index("ix_distribuicao_maquinas_maquina", "distribuicao_maquinas", ["machine_id", "estado"])


def downgrade() -> None:
    op.drop_index("ix_distribuicao_maquinas_maquina", table_name="distribuicao_maquinas")
    op.drop_index("ix_distribuicao_maquinas_estado", table_name="distribuicao_maquinas")
    op.drop_table("distribuicao_maquinas")
    op.drop_index("ix_distribuicoes_criada_em", table_name="distribuicoes")
    op.drop_index("ix_distribuicoes_automacao", table_name="distribuicoes")
    op.drop_index("ix_distribuicoes_versao", table_name="distribuicoes")
    op.drop_table("distribuicoes")
    op.drop_table("componentes")
    op.drop_table("inventarios_de_maquina")
    op.drop_constraint("ck_machines_ambiente", "machines", type_="check")
    op.drop_column("machines", "ambiente")
    op.drop_column("machines", "grupo")

