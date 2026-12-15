"""Dados das automações (ADR-071): só o registro administrativo. Só o Storage escreve aqui.

Nenhuma tabela guarda conteúdo de banco, dump ou backup: os arquivos ficam nas máquinas ou num local autorizado, e aqui
fica onde estão, o tamanho e o hash. A exceção é passageira (ADR-075): o dump que a pessoa escolhe ou arrasta na etapa
Dados fica cifrado numa pasta do Portal só até o Agent restaurar (ou vencer), e ``dados_envios`` diz onde e até quando.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from infrastructure.database import Base


class ConjuntoDeDadosRecord(Base):
    """O conjunto de dados de uma automação: a identidade oficial, a tecnologia, a estrutura e a política de backup."""

    __tablename__ = "conjuntos_de_dados"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), nullable=False,
                                               unique=True)
    chave: Mapped[str] = mapped_column(String(80), nullable=False)
    identidade: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    tipo: Mapped[str] = mapped_column(String(30), nullable=False)
    tecnologia: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # A estrutura dos dados oficiais, pela última validação da principal (null: ainda não validada).
    estrutura: Mapped[int | None] = mapped_column(Integer, nullable=True)
    declaracao: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # Banco externo: as referências da conexão (variáveis e segredo), nunca valores.
    conexao: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # {ativo, intervalo_horas, retencao_dias, testar, local}
    politica_de_backup: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    proximo_backup_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Preparação inicial (ADR-073): {maquina_id, tipo, caminho?, backup_id?, escolhida_por, escolhida_em}; o Portal
    # inicia a operação quando a versão fica instalada na máquina e limpa (null) — nunca roda numa atualização.
    preparacao: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MaquinaDoConjuntoRecord(Base):
    """O papel de uma máquina no conjunto: principal (uma só), usa_principal, copia ou antiga_principal."""

    __tablename__ = "maquinas_do_conjunto"
    __table_args__ = (
        Index("uq_conjunto_uma_principal", "conjunto_id", unique=True, postgresql_where=text("papel = 'principal'")),
    )

    conjunto_id: Mapped[str] = mapped_column(ForeignKey("conjuntos_de_dados.id", ondelete="CASCADE"), primary_key=True)
    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True)
    papel: Mapped[str] = mapped_column(String(20), nullable=False)
    # A identidade que esta máquina deve ter: a oficial (principal, usa_principal) ou a da cópia.
    identidade: Mapped[str] = mapped_column(String(36), nullable=False)
    bloqueio: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # O que a última validação na máquina leu de dentro dos dados.
    identidade_lida: Mapped[str | None] = mapped_column(String(36), nullable=True)
    estrutura: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dados_presentes: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    validacao: Mapped[str | None] = mapped_column(String(20), nullable=True)  # ok | falhou
    validacao_codigo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validacao_detalhe: Mapped[str | None] = mapped_column(Text, nullable=True)
    validado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class OperacaoDeDadosRecord(Base):
    """Uma operação coordenada pelo Portal, com os passos e o resultado de cada um."""

    __tablename__ = "operacoes_de_dados"
    __table_args__ = (
        # Uma operação que mexe nos dados por conjunto (duas migrações juntas, ou uma transferência e uma restauração,
        # nunca).
        Index("uq_conjunto_uma_operacao_exclusiva", "conjunto_id", unique=True,
              postgresql_where=text("exclusiva AND estado IN ('em_andamento', 'recuperando')")),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conjunto_id: Mapped[str] = mapped_column(ForeignKey("conjuntos_de_dados.id", ondelete="CASCADE"), nullable=False,
                                             index=True)
    tipo: Mapped[str] = mapped_column(String(30), nullable=False)
    exclusiva: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    estado: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    origem_machine_id: Mapped[str | None] = mapped_column(ForeignKey("machines.id", ondelete="SET NULL"), nullable=True)
    destino_machine_id: Mapped[str | None] = mapped_column(ForeignKey("machines.id", ondelete="SET NULL"), nullable=True)
    versao: Mapped[str] = mapped_column(String(64), nullable=False)
    argumentos: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    passos: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # A autorização temporária da transferência entre Agents: some quando a operação termina.
    token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_valido_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    codigo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)
    pedido_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    automatica: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    terminada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BackupDeDadosRecord(Base):
    """Um backup (ou a proteção antes de substituir ou migrar): onde está, tamanho, hash, identidade e estrutura."""

    __tablename__ = "backups_de_dados"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    conjunto_id: Mapped[str] = mapped_column(ForeignKey("conjuntos_de_dados.id", ondelete="CASCADE"), nullable=False,
                                             index=True)
    machine_id: Mapped[str | None] = mapped_column(ForeignKey("machines.id", ondelete="SET NULL"), nullable=True)
    arquivo_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)  # backup | protecao
    local: Mapped[str | None] = mapped_column(Text, nullable=True)
    tamanho: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    tecnologia: Mapped[str | None] = mapped_column(String(20), nullable=True)
    estrutura: Mapped[int | None] = mapped_column(Integer, nullable=True)
    identidade: Mapped[str | None] = mapped_column(String(36), nullable=True)
    operacao_id: Mapped[str | None] = mapped_column(ForeignKey("operacoes_de_dados.id", ondelete="SET NULL"),
                                                    nullable=True)
    validacao: Mapped[str | None] = mapped_column(String(20), nullable=True)  # ok | falhou (testar_backup)
    validado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retencao_dias: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)


class EnvioDeDadosRecord(Base):
    """Um dump enviado pela tela (ADR-075): cifrado em ``<pasta de dados>/dados-enviados/<id>.bin`` com uma chave só
    dele (guardada aqui, cifrada com a chave do Portal), até o restaurar terminar ou vencer."""

    __tablename__ = "dados_envios"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), nullable=False,
                                               index=True)
    nome: Mapped[str] = mapped_column(String(200), nullable=False)
    tamanho: Mapped[int] = mapped_column(BigInteger, nullable=False)
    recebido: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    partes: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    chave_cifrada: Mapped[str] = mapped_column(Text, nullable=False)
    operacao_id: Mapped[str | None] = mapped_column(ForeignKey("operacoes_de_dados.id", ondelete="SET NULL"),
                                                    nullable=True)
    criado_por: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    baixado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    apagado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
