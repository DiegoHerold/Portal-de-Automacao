"""notificações por evento e distribuição aberta (ADR-095)

- ``notification_preferences``: ``eventos`` (a escolha de cada evento: abrangência, canais e automações) e
  ``email_destino``. Quem já tinha linha gravada leva a escolha: tipo ligado vira "todas as automações" no portal e
  por e-mail (como era); desligado vira "não receber". Nada volta ligado pelo padrão novo.
- ``notification_deliveries``: um aviso por pessoa (não mais por endereço), com ``no_portal`` e e-mail opcional.
- ``distribuicoes``: ``encerrada_em``/``encerrada_por``. As que já acabaram ficam encerradas (não abrem a aba
  Distribuição de repente).
- ``distribuicao_rascunhos``: a distribuição em configuração, uma por automação.

Revision ID: f1a2b3c4d5e6
Revises: e0f1a2b3c4d5
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f1a2b3c4d5e6"
down_revision = "e0f1a2b3c4d5"
branch_labels = None
depends_on = None

DOS_TIPOS = {"atencao": "intervencao", "termino": "concluida", "erro": "falha",
             "maquina_offline": "maquina_indisponivel", "fila_parada": "fila_sem_processamento"}
INFRA = ("maquina_indisponivel", "fila_sem_processamento")
ABERTOS = ("na_fila", "enviada", "baixando", "verificando", "preparando", "testando", "aguardando_configuracao")


def _eventos(tipos: list[str]) -> dict:
    ligados = {DOS_TIPOS[t] for t in tipos or [] if t in DOS_TIPOS}
    saida = {}
    for evento in ("intervencao", "concluida", "falha", *INFRA):
        if evento in ligados:
            saida[evento] = {"abrangencia": "receber" if evento in INFRA else "todas", "portal": True, "email": True,
                             "automacoes": []}
        else:
            saida[evento] = {"abrangencia": "nenhuma", "portal": True, "email": False, "automacoes": []}
    return saida


def upgrade() -> None:
    op.add_column("notification_preferences", sa.Column("eventos", JSONB(), nullable=True))
    op.add_column("notification_preferences", sa.Column("email_destino", sa.String(255), nullable=True))
    conexao = op.get_bind()
    for user_id, tipos in conexao.execute(sa.text("SELECT user_id, tipos FROM notification_preferences")).all():
        conexao.execute(sa.text("UPDATE notification_preferences SET eventos = CAST(:e AS jsonb) WHERE user_id = :u"),
                        {"e": json.dumps(_eventos(list(tipos or []))), "u": user_id})

    op.add_column("notification_deliveries",
                  sa.Column("no_portal", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.alter_column("notification_deliveries", "email", existing_type=sa.String(255), nullable=True)
    op.drop_constraint("uq_notification_deliveries_endereco", "notification_deliveries", type_="unique")
    # Duas linhas da mesma pessoa na mesma ocorrência (endereços diferentes) não cabem na regra nova: fica a primeira.
    op.execute("""
        DELETE FROM notification_deliveries d USING notification_deliveries o
        WHERE d.notification_id = o.notification_id AND d.user_id = o.user_id AND d.id > o.id
    """)
    op.create_unique_constraint("uq_notification_deliveries_pessoa", "notification_deliveries",
                                ["notification_id", "user_id"])

    op.add_column("distribuicoes", sa.Column("encerrada_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("distribuicoes", sa.Column("encerrada_por", sa.Integer(),
                                             sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    abertos = ", ".join(f"'{e}'" for e in ABERTOS)
    op.execute(f"""
        UPDATE distribuicoes d SET encerrada_em = now()
        WHERE d.cancelada_em IS NULL AND NOT EXISTS (
            SELECT 1 FROM distribuicao_maquinas m WHERE m.distribuicao_id = d.id AND m.estado IN ({abertos}))
    """)

    op.create_table(
        "distribuicao_rascunhos",
        sa.Column("automation_id", sa.Integer(), sa.ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("automation_version_id", sa.Integer(), sa.ForeignKey("automation_versions.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("maquinas", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("filtros", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("etapa", sa.String(20), nullable=False, server_default="escolha"),
        sa.Column("criado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("atualizado_por", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("distribuicao_rascunhos")
    op.drop_column("distribuicoes", "encerrada_por")
    op.drop_column("distribuicoes", "encerrada_em")
    op.drop_constraint("uq_notification_deliveries_pessoa", "notification_deliveries", type_="unique")
    op.execute("DELETE FROM notification_deliveries WHERE email IS NULL")
    op.alter_column("notification_deliveries", "email", existing_type=sa.String(255), nullable=False)
    op.create_unique_constraint("uq_notification_deliveries_endereco", "notification_deliveries",
                                ["notification_id", "email"])
    op.drop_column("notification_deliveries", "no_portal")
    op.drop_column("notification_preferences", "email_destino")
    op.drop_column("notification_preferences", "eventos")
