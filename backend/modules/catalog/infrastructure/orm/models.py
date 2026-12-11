from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from infrastructure.database import Base


class CatalogCategoryRecord(Base):
    __tablename__ = "categories"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class CatalogAutomationRecord(Base):
    __tablename__ = "automations"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    slug: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    key: Mapped[str | None] = mapped_column(String(180), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), nullable=False)
    executor_type: Mapped[str] = mapped_column(String(50), nullable=False)
    package_url: Mapped[str | None] = mapped_column(Text)
    package_sha256: Mapped[str | None] = mapped_column(String(120))
    default_priority: Mapped[str] = mapped_column(String(20), default="normal", nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="active", nullable=False, index=True)
    tags_json: Mapped[list | None] = mapped_column(JSONB)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    # Apagada (10/12/2026): some de todas as telas, sem volta; a linha fica para o histórico e a auditoria.
    apagada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CatalogAutomationSourceRecord(Base):
    __tablename__ = "automation_sources"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id"), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(30), nullable=False)
    integration_id: Mapped[int | None] = mapped_column(ForeignKey("github_integrations.id"))
    owner: Mapped[str | None] = mapped_column(String(200))
    repository: Mapped[str | None] = mapped_column(String(200))
    branch: Mapped[str | None] = mapped_column(String(200))
    automation_path: Mapped[str | None] = mapped_column(Text)
    manifest_path: Mapped[str | None] = mapped_column(Text)
    workspace_path: Mapped[str | None] = mapped_column(Text)
    last_commit_sha: Mapped[str | None] = mapped_column(String(64))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_status: Mapped[str | None] = mapped_column(String(30))
    original_filename: Mapped[str | None] = mapped_column(Text)
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_sha256: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class GithubIntegrationRecord(Base):
    __tablename__ = "github_integrations"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # "app": instalação do GitHub App (installation_id). "oauth": conta ligada pelo código em
    # github.com/login/device (04/12/2026), com o token da pessoa cifrado (Fernet do Portal). "token": token
    # fine-grained colado na tela (09/12/2026, só leitura de Contents nos repositórios escolhidos), também cifrado.
    auth_kind: Mapped[str] = mapped_column(String(10), nullable=False, default="app", server_default="app")
    installation_id: Mapped[int | None] = mapped_column(Integer, unique=True, nullable=True, index=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(Text)
    token_scopes: Mapped[str | None] = mapped_column(String(200))
    account_login: Mapped[str] = mapped_column(String(200), nullable=False)
    account_type: Mapped[str] = mapped_column(String(30), nullable=False)
    connected_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # desativada
    nome: Mapped[str | None] = mapped_column(String(100))
    token_expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validacao: Mapped[str | None] = mapped_column(String(30))  # ok | token_invalido | sem_acesso | sem_rede | erro
    validacao_mensagem: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class GithubOauthConfigRecord(Base):
    """O Client ID do OAuth App colado na tela (uma linha só, id 1). ``GITHUB_OAUTH_CLIENT_ID`` no .env vale mais."""

    __tablename__ = "github_oauth_config"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class GithubDeviceFlowRecord(Base):
    """Um pedido de código (device flow). O ``device_code`` fica só aqui, cifrado; nunca vai ao navegador."""

    __tablename__ = "github_device_flows"
    __table_args__ = {"extend_existing": True}

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(100), nullable=False)
    device_code_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    user_code: Mapped[str] = mapped_column(String(20), nullable=False)
    interval_s: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(20))
    integration_id: Mapped[int | None] = mapped_column(ForeignKey("github_integrations.id", ondelete="SET NULL"))
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CatalogAutomationVersionRecord(Base):
    __tablename__ = "automation_versions"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id"), nullable=False, index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("automation_sources.id"))
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    manifest_id: Mapped[str | None] = mapped_column(ForeignKey("automation_manifests.id"))
    package_id: Mapped[str | None] = mapped_column(ForeignKey("automation_packages.id"))
    runtime_version_id: Mapped[str | None] = mapped_column(ForeignKey("runtime_versions.id"))
    manifest: Mapped[dict] = mapped_column(JSONB, nullable=False)
    manifest_schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    runtime_id: Mapped[str] = mapped_column(String(80), nullable=False)
    runtime_version: Mapped[str | None] = mapped_column(String(40))
    entrypoint_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entrypoint: Mapped[dict] = mapped_column(JSONB, nullable=False)
    application_type: Mapped[str] = mapped_column(String(20), nullable=False, default="source")
    application_path: Mapped[str | None] = mapped_column(Text)
    artifact_bucket: Mapped[str] = mapped_column(String(200), nullable=False)
    artifact_object_key: Mapped[str] = mapped_column(Text, nullable=False)
    artifact_size: Mapped[int] = mapped_column(Integer, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(120), nullable=False)
    source_commit_sha: Mapped[str | None] = mapped_column(String(64))
    source_path: Mapped[str | None] = mapped_column(Text)
    release_notes: Mapped[str | None] = mapped_column(Text)
    source_repository: Mapped[str | None] = mapped_column(Text)
    source_branch: Mapped[str | None] = mapped_column(String(200))
    source_tag: Mapped[str | None] = mapped_column(String(200))
    build_id: Mapped[str | None] = mapped_column(String(120))
    created_by: Mapped[str | None] = mapped_column(String(255))
    published_by: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="validating")
    validation_errors: Mapped[list | None] = mapped_column(JSONB)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deprecated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    # Publicação assinada (27/11/2026): falso nas versões de antes dela ("sem assinatura"); as novas
    # nascem "aguardando assinatura". Sem assinatura válida, nada vai ao Agent.
    assinatura_exigida: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    # Agent 0.5.0 (10/12/2026): variáveis de ambiente e segredos que o pacote usa (``biason-requisitos/1``).
    requisitos: Mapped[dict | None] = mapped_column(JSONB)


class AutomationManifestRecord(Base):
    __tablename__ = "automation_manifests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    automation_version_id: Mapped[int] = mapped_column(ForeignKey("automation_versions.id"), nullable=False, index=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    raw_content: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_content: Mapped[dict] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    validation_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    validation_errors: Mapped[list | None] = mapped_column(JSONB)
    validator_version: Mapped[str] = mapped_column(String(40), nullable=False, default="catalog-v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AutomationPackageRecord(Base):
    __tablename__ = "automation_packages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    automation_version_id: Mapped[int] = mapped_column(ForeignKey("automation_versions.id"), nullable=False, index=True)
    stored_object_id: Mapped[str] = mapped_column(ForeignKey("stored_objects.id"), nullable=False, index=True)
    package_format: Mapped[str] = mapped_column(String(20), nullable=False)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    signature: Mapped[str | None] = mapped_column(Text)
    signature_algorithm: Mapped[str | None] = mapped_column(String(80))
    signing_key_id: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    validation_result: Mapped[dict | None] = mapped_column(JSONB)
    # 09/12/2026: a identidade do conteúdo (lista de arquivos com hash, ``portal_automacoes.pacote``) e o manifesto de
    # publicação (arquivos, origem, o que ficou fora). Só os pacotes publicados por rascunho têm.
    conteudo_sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    manifesto_de_publicacao: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RuntimeRecord(Base):
    __tablename__ = "runtimes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class RuntimeVersionRecord(Base):
    __tablename__ = "runtime_versions"
    __table_args__ = (
        UniqueConstraint(
            "runtime_id",
            "version",
            "operating_system",
            "architecture",
            name="uq_runtime_version_platform",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    runtime_id: Mapped[str] = mapped_column(ForeignKey("runtimes.id"), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    operating_system: Mapped[str] = mapped_column(String(80), nullable=False)
    architecture: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    minimum_agent_version: Mapped[str | None] = mapped_column(String(50))
    supported_entrypoints: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    supported_execution_modes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deprecated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RuntimeArtifactRecord(Base):
    __tablename__ = "runtime_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    runtime_version_id: Mapped[str] = mapped_column(ForeignKey("runtime_versions.id"), nullable=False, index=True)
    stored_object_id: Mapped[str] = mapped_column(ForeignKey("stored_objects.id"), nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    signature: Mapped[str | None] = mapped_column(Text)
    signature_algorithm: Mapped[str | None] = mapped_column(String(80))
    signing_key_id: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AutomationItemRecord(Base):
    """Item do cadastro de uma automação (Fase 5): empresa, nota, cliente..."""

    __tablename__ = "automation_items"
    __table_args__ = (UniqueConstraint("automation_id", "chave", name="uq_automation_items_chave"),)

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), nullable=False)
    chave: Mapped[str] = mapped_column(String(120), nullable=False)
    rotulo: Mapped[str] = mapped_column(String(255), nullable=False)
    grupo_chave: Mapped[str | None] = mapped_column(String(120), nullable=True)
    atributos: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str | None] = mapped_column(String(120))
    updated_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AutomationFormRecord(Base):
    """Campos da automação editados no Portal (Fase 7). Sem linha: vale o que o manifesto sugere."""

    __tablename__ = "automation_forms"

    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True)
    entrada: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    colunas: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    item: Mapped[dict | None] = mapped_column(JSONB, nullable=True)  # nome, chave e grupo vindos da declaração
    versao: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_by: Mapped[str | None] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AutomationItemProposalRecord(Base):
    """Tabela de itens que a automação mandou ao conectar, à espera de aprovação (Fase 8)."""

    __tablename__ = "automation_item_proposals"

    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True)
    linhas: Mapped[list] = mapped_column(JSONB, nullable=False)
    resumo: Mapped[dict] = mapped_column(JSONB, nullable=False)
    instancia_id: Mapped[str | None] = mapped_column(String(80))
    recebida_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# ------------------------------------------------------------------ publicação assinada (27/11/2026)


class PedidoDeAssinaturaRecord(Base):
    """O que vai ser assinado (manifesto e hash fixos), 10 min, uso único, e como terminou. É também o
    histórico de assinaturas (assinada ou recusada, com o motivo)."""

    __tablename__ = "catalogo_pedidos_de_assinatura"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    automation_version_id: Mapped[int] = mapped_column(ForeignKey("automation_versions.id", ondelete="CASCADE"), nullable=False)
    manifesto: Mapped[dict] = mapped_column(JSONB, nullable=False)
    manifesto_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    criado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    iniciado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    usado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resultado: Mapped[str | None] = mapped_column(String(12))
    motivo: Mapped[str | None] = mapped_column(String(40))
    codigo: Mapped[str | None] = mapped_column(String(40))
    conta_microsoft_oid: Mapped[str | None] = mapped_column(String(36))
    ip: Mapped[str | None] = mapped_column(String(80))
    destinos: Mapped[list | None] = mapped_column(JSONB)


class PublicacaoRecord(Base):
    """O envelope assinado de uma versão (``contracts/release/v1/manifesto-assinado``)."""

    __tablename__ = "catalogo_publicacoes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    automation_version_id: Mapped[int] = mapped_column(ForeignKey("automation_versions.id", ondelete="CASCADE"),
                                                       nullable=False, unique=True)
    # Nulo no tipo pasta (Fase 5c): o código fica na pasta da máquina, sem pacote.
    package_id: Mapped[str | None] = mapped_column(ForeignKey("automation_packages.id"), nullable=True)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)
    chave: Mapped[str] = mapped_column(String(120), nullable=False)
    versao: Mapped[str] = mapped_column(String(64), nullable=False)
    envelope: Mapped[dict] = mapped_column(JSONB, nullable=False)
    manifesto_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    declaracao_sequencia: Mapped[int] = mapped_column(Integer, nullable=False)
    pedido_id: Mapped[str | None] = mapped_column(ForeignKey("catalogo_pedidos_de_assinatura.id", ondelete="SET NULL"))
    assinada_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    conta_microsoft_oid: Mapped[str | None] = mapped_column(String(36))
    assinada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DeclaracaoDeChavesRecord(Base):
    """Uma declaração de chaves recebida e conferida contra a raiz. ``documento``: o texto como chegou
    (é o que vai ao Agent). A vigente é a de maior sequência."""

    __tablename__ = "catalogo_declaracoes_de_chaves"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    sequencia: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    emitida_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valida_ate: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raiz_key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    documento: Mapped[str] = mapped_column(Text, nullable=False)
    documento_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    chaves: Mapped[list] = mapped_column(JSONB, nullable=False)
    enviada_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    enviada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PedidoDeDeclaracaoRecord(Base):
    """Um ``pedido-de-declaracao.json`` preparado (as chaves públicas lidas do Key Vault)."""

    __tablename__ = "catalogo_pedidos_de_declaracao"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    sequencia: Mapped[int] = mapped_column(Integer, nullable=False)
    documento: Mapped[dict] = mapped_column(JSONB, nullable=False)
    criado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    conta_microsoft_oid: Mapped[str | None] = mapped_column(String(36))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AutomacaoLocalRecord(Base):
    """Pasta local (Fase 5b): a automação que veio de uma pasta de uma máquina, sem assinatura. Só roda pela janela
    daquela máquina; o caminho fica só na máquina (aqui, o nome da pasta, para mostrar)."""

    __tablename__ = "automacoes_locais"
    __table_args__ = (UniqueConstraint("machine_id", "chave_da_pasta", name="uq_automacao_local_maquina_chave"),)

    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True)
    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), nullable=False, index=True)
    chave_da_pasta: Mapped[str] = mapped_column(String(180), nullable=False)
    pasta: Mapped[str] = mapped_column(String(255), nullable=False)
    registrada_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    registrada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RascunhoDePublicacaoRecord(Base):
    """Uma publicação em preparo (09/12/2026): do GitHub (o commit exato) ou de uma pasta local enviada pelo navegador.
    Guarda o relatório do pacote; os arquivos ficam na pasta de rascunhos do Portal até publicar ou vencer."""

    __tablename__ = "catalogo_rascunhos_de_publicacao"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    origem: Mapped[str] = mapped_column(String(10), nullable=False)  # github | pasta
    # aguardando_envio | enviando | pronto | com_pendencias | publicado | descartado | falhou
    situacao: Mapped[str] = mapped_column(String(20), nullable=False)
    integration_id: Mapped[int | None] = mapped_column(ForeignKey("github_integrations.id", ondelete="SET NULL"))
    repositorio: Mapped[str | None] = mapped_column(String(300))  # dono/repositorio
    referencia: Mapped[str | None] = mapped_column(String(255))  # o ramo, a tag ou o commit escolhido
    tipo_de_referencia: Mapped[str | None] = mapped_column(String(10))  # ramo | tag | commit
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    caminho: Mapped[str | None] = mapped_column(String(300))  # GitHub: a pasta do automation.yaml ("" = a raiz)
    nome_da_pasta: Mapped[str | None] = mapped_column(String(255))
    chave: Mapped[str | None] = mapped_column(String(160))
    versao: Mapped[str | None] = mapped_column(String(60))
    plano: Mapped[dict | None] = mapped_column(JSONB)
    arquivos: Mapped[list | None] = mapped_column(JSONB)  # pasta: os arquivos aprovados (caminho, tamanho)
    envio_tamanho: Mapped[int | None] = mapped_column(BigInteger)
    envio_sha256: Mapped[str | None] = mapped_column(String(64))
    envio_recebido: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    pacote_sha256: Mapped[str | None] = mapped_column(String(64))
    pacote_tamanho: Mapped[int | None] = mapped_column(BigInteger)
    conteudo_sha256: Mapped[str | None] = mapped_column(String(64))
    automation_version_id: Mapped[int | None] = mapped_column(ForeignKey("automation_versions.id", ondelete="SET NULL"))
    erro: Mapped[str | None] = mapped_column(Text)
    criado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False,
                                                index=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expira_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ComponenteRecord(Base):
    """Catálogo de componentes (Fase 3, 09/12/2026): o que as automações pedem em ``requisitos.programas``, com as
    regras de detecção (``contracts/desired-state/v1/README.md``) e como instalar."""

    __tablename__ = "componentes"

    chave: Mapped[str] = mapped_column(String(120), primary_key=True)
    nome: Mapped[str] = mapped_column(String(120), nullable=False)
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)
    descricao: Mapped[str | None] = mapped_column(Text)
    regras: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    instalacao: Mapped[str] = mapped_column(String(10), nullable=False)
    runtime_chave: Mapped[str | None] = mapped_column(String(120))
    instrucoes: Mapped[str | None] = mapped_column(Text)
    origem_oficial: Mapped[str | None] = mapped_column(String(300))
    licenca: Mapped[str | None] = mapped_column(String(120))
    precisa_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    precisa_reiniciar: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    politica_de_atualizacao: Mapped[str | None] = mapped_column(String(300))
    sistemas: Mapped[list] = mapped_column(JSONB, nullable=False, default=lambda: ["windows"])
    arquiteturas: Mapped[list] = mapped_column(JSONB, nullable=False, default=lambda: ["x64"])
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ConfiguracaoDaAutomacaoRecord(Base):
    """Configuração geral de uma automação (Fase 4, 10/12/2026): só os campos de ``configuracao`` do automation.yaml,
    nunca segredo. Valor vazio não é guardado."""

    __tablename__ = "configuracoes_de_automacao"

    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True)
    valores: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RequisitosDaAutomacaoRecord(Base):
    """O que a pessoa decidiu sobre os requisitos analisados (Agent 0.5.0, 10/12/2026). Os valores ficam no cofre."""

    __tablename__ = "requisitos_de_automacao"

    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True)
    decisoes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ConfiguracaoDaMaquinaRecord(Base):
    """A configuração de uma automação numa máquina: vale por cima da geral (Fase 4)."""

    __tablename__ = "configuracoes_de_automacao_por_maquina"

    automation_id: Mapped[int] = mapped_column(ForeignKey("automations.id", ondelete="CASCADE"), primary_key=True)
    machine_id: Mapped[str] = mapped_column(ForeignKey("machines.id", ondelete="CASCADE"), primary_key=True)
    valores: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    atualizado_por: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
