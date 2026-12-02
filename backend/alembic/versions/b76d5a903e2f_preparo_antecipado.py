"""Distribuição de versões assinadas por máquina e runtime do Windows PowerShell."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "b76d5a903e2f"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("catalogo_pedidos_de_assinatura", sa.Column("destinos", JSONB(), nullable=True))
    op.create_table(
        "preparos_de_automacao",
        sa.Column("machine_id", sa.String(80), sa.ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("automation_version_id", sa.Integer(), sa.ForeignKey("automation_versions.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("python", sa.String(20), nullable=True),
    )
    op.create_index("ix_preparos_de_automacao_versao", "preparos_de_automacao", ["automation_version_id"])
    op.execute("""
        INSERT INTO runtimes (id, key, name, description, status)
        VALUES ('builtin-powershell', 'powershell', 'Windows PowerShell',
                'Runtime do Windows usado pelo Portal Biason para executar scripts assinados.', 'active')
        ON CONFLICT (key) DO NOTHING
    """)
    op.execute("""
        INSERT INTO runtime_versions
            (id, runtime_id, version, operating_system, architecture, status,
             supported_entrypoints, supported_execution_modes, metadata, published_at)
        SELECT 'builtin-powershell-5.1.0', id, '5.1.0', 'windows', 'x64', 'published',
               '["powershell-script"]'::jsonb, '["background","interactive","browser"]'::jsonb, '{}'::jsonb, now()
        FROM runtimes WHERE key = 'powershell'
        ON CONFLICT (runtime_id, version, operating_system, architecture) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_table("preparos_de_automacao")
    op.drop_column("catalogo_pedidos_de_assinatura", "destinos")
    # Preserva a entrada de catálogo, que pode já estar em uso por automações publicadas.
