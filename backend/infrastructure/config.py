import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
# Cofre do Azure Key Vault (nuvem pública: o escopo é https://vault.azure.net) e nome de chave do cofre.
_COFRE = re.compile(r"https://[a-z0-9](?:[a-z0-9-]{1,22}[a-z0-9])?\.vault\.azure\.net/?", re.IGNORECASE)
_NOME_DE_CHAVE = re.compile(r"[0-9A-Za-z-]{1,127}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Portal Automacoes API"
    api_v1_prefix: str = "/api/v1"
    environment: Literal["development", "test", "production"] = "development"
    secret_key: str = Field(default="change-me", min_length=8)
    access_token_expire_minutes: int = 60
    algorithm: str = "HS256"

    postgres_server: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_user: str = "portal"
    postgres_password: str = "portal"
    postgres_db: str = "portal_automacoes"
    # Conexões da API com o banco: as que ficam abertas e as que abrem a mais no pico. A soma decide as vagas da API
    # (infrastructure/vagas.py) e tem de caber no max_connections do PostgreSQL (padrão 100, com o worker e o beat).
    db_pool_size: int = Field(default=20, ge=1, le=200)
    db_max_overflow: int = Field(default=40, ge=0, le=400)

    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_result_backend: str = "redis://127.0.0.1:6379/1"

    frontend_url: str = "http://localhost:3000"
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    first_superuser_email: str = "admin@portal.local"
    first_superuser_password: str = "admin123"
    first_superuser_name: str = "Administrator"

    eta_percentile: int = 75
    eta_window: int = 20
    worker_heartbeat_window_seconds: int = 60

    # Limites do WebSocket do Agent: fonte única em contracts/protocol/v1/limits.json (o Agent lê o
    # mesmo arquivo). Aqui só o que é interno do Portal: comandos por volta de entrega e o tempo sem
    # mensagem nenhuma até soltar a conexão (nunca menor que o offline_after_seconds do Agent).
    agent_gateway_max_pending_commands_per_agent: int = 50
    agent_gateway_idle_timeout_seconds: int = 120

    backend_public_url: str = "http://localhost:8000"

    # E-mail pelo Microsoft Graph (Fase 6; centralizado em 13/11/2026). O segredo só vem do .env.
    # Aceita os nomes do Biason Comunica (ENTRA_TENANT_ID, ENTRA_CLIENT_ID, ENTRA_CLIENT_SECRET).
    # NOTIFICACOES_EMAIL_LIGADO: true/false força; sem a variável, liga sozinho quando os quatro
    # dados (tenant, aplicativo, segredo e remetente) estão no .env.
    notificacoes_email_ligado: bool | None = None
    graph_tenant_id: str = Field(default="", validation_alias=AliasChoices("graph_tenant_id", "entra_tenant_id"))
    graph_client_id: str = Field(default="", validation_alias=AliasChoices("graph_client_id", "entra_client_id"))
    graph_client_secret: SecretStr = Field(default=SecretStr(""),
                                           validation_alias=AliasChoices("graph_client_secret", "entra_client_secret"))
    graph_remetente: str = ""

    # Login com conta Microsoft (Entra ID, 27/11/2026): registro de aplicativo próprio, separado do
    # e-mail (GRAPH_*). Desligado por padrão; o login por e-mail e senha continua sempre. Só liga com
    # os três dados preenchidos e o locatário (tenant) como GUID: nada de "common"/"organizations".
    # A URI de retorno é {BACKEND_PUBLIC_URL}{API_V1_PREFIX}/auth/microsoft/retorno.
    microsoft_login_ligado: bool = False
    microsoft_tenant_id: str = ""
    microsoft_login_client_id: str = ""
    microsoft_login_client_secret: SecretStr = SecretStr("")
    # 30/11/2026: o primeiro login liga sozinho a conta Microsoft à pessoa do Portal cujo e-mail é o
    # nome de login do Entra (UPN). Desligado: cada pessoa liga em Configurações, já logada.
    microsoft_ligar_pelo_email: bool = True
    # 30/11/2026: quando o segredo do registro "Login" vence no Entra (AAAA-MM-DD, como o Entra mostra em
    # "Certificados e segredos"). Só para Configurações > Publicação avisar quando renovar.
    microsoft_login_segredo_vence_em: str = ""

    # Publicação assinada (Fase 2 do Agent novo, 27/11/2026): "Assinar e publicar" pede o login
    # Microsoft de novo (registro de aplicativo próprio, "Publicação", com a permissão delegada do Key
    # Vault) e assina no Azure Key Vault com a chave de conteúdo. Desligada por padrão: sem ela o
    # Portal funciona igual, mas nada assinado vai ao Agent. Usa o MICROSOFT_TENANT_ID do login.
    # A URI de retorno é {BACKEND_PUBLIC_URL}{API_V1_PREFIX}/publicacao/microsoft/retorno.
    microsoft_publicacao_client_id: str = ""
    # Fase 5c: o registro de aplicativo público "Portal Biason (Agent)", com que a janela da máquina entra na
    # Microsoft pela conta do Windows (WAM) ou pelo navegador do sistema. Sem ele, a janela entra só por e-mail e senha.
    microsoft_agent_client_id: str = ""
    microsoft_publicacao_client_secret: SecretStr = SecretStr("")
    publicacao_keyvault_url: str = ""
    publicacao_chave_agent: str = ""
    publicacao_chave_conteudo: str = ""
    publicacao_oid_do_publicador: str = ""
    # 30/11/2026: quando o segredo do registro "Publicação" vence no Entra (AAAA-MM-DD). Só para o aviso.
    microsoft_publicacao_segredo_vence_em: str = ""

    storage_backend: Literal["local", "s3"] = "local"
    local_storage_path: str = "data/packages"
    s3_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None
    s3_region: str = "us-east-1"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_use_path_style: bool = True
    packages_bucket_name: str = "automation-packages"
    # 30/11/2026: o instalador do Agent vem no projeto (agent/instalador/, montado por agent/build/montar.ps1
    # -ParaOProjeto); o Portal só oferece para baixar. Vazio: a pasta do repositório.
    agent_instalador_dir: str = ""
    # Fase 4: as versões do Portal Biason assinadas no PC de quem monta (agent/versoes/<versao>/, montadas por
    # agent/build/montar.ps1 -Publicar); o Portal confere e distribui pelos anéis. Vazio: a pasta do repositório.
    agent_versoes_dir: str = ""
    # Fase 5: o Python das automações (agent/runtimes/<chave>/<versao>/, assinado no PC com a chave de conteúdo por
    # tools/publicacao/publicacao.py assinar-runtime); o Agent baixa na primeira automação que pede. Vazio: a pasta do
    # repositório.
    agent_runtimes_dir: str = ""

    max_upload_size_mb: int = 200
    import_staging_ttl_seconds: int = 1800
    # 09/12/2026: a pasta de trabalho dos rascunhos de publicação (o que veio do GitHub ou da pasta local, antes de
    # virar versão). Limpa sozinha quando o rascunho vence ou é publicado.
    publicacao_rascunhos_path: str = "data/rascunhos"
    # Agent 0.5.0 (ADR-066): a pasta da chave de conteúdo que assina no Portal (``chave-conteudo-privada.pem``, cifrada
    # com senha, e ``chave-conteudo.pem``). A senha nunca fica no Portal: vem na tela, a cada publicação. Vazio = sem
    # assinar no Portal. Fora do repositório e do armazenamento, legível só pela conta do Portal.
    publicacao_pasta_da_chave: str = ""
    publicacao_rascunho_horas: int = 24
    # 15/12/2026: a pasta de dados do Portal, a mesma PORTAL_DATA_DIR do portal.ps1/portal.sh. Vazio = a pasta de cima
    # de LOCAL_STORAGE_PATH (onde os scripts põem ``packages``). Sem PUBLICACAO_PASTA_DA_CHAVE, a chave que assina fica
    # em ``<pasta de dados>/chave-do-portal``; os dumps enviados pela tela, cifrados, em ``<pasta de dados>/dados-enviados``.
    portal_data_dir: str = ""
    # Sem declaração de chaves, o Portal procura ``declaracao*.json`` na pasta da chave e em ``local/`` (15/12/2026).
    publicacao_procurar_declaracao_local: bool = True
    # ADR-075: o dump que a pessoa escolhe ou arrasta na etapa Dados sobe cifrado, o Agent baixa e o Portal apaga depois
    # do restaurar (ou nesta validade, sem uso).
    dados_envio_max_mb: int = 4096
    dados_envio_horas: int = 24
    # O tarball de um commit traz o repositório inteiro: o limite é maior que o do pacote.
    github_tarball_max_mb: int = 500
    # Aberto, o tarball não pode passar disto (arquivos que comprimem muito enchem o disco do Portal).
    github_extraido_max_mb: int = 2048
    # As dependências Python das automações (requirements.txt com nome==versão): ao publicar, o Portal busca a wheel
    # de cada uma neste índice (API simples em JSON, PEP 691: o PyPI ou um espelho) e guarda por hash nesta pasta.
    python_indice_url: str = "https://pypi.org/simple"
    python_wheels_cache_path: str = "data/wheels"

    github_app_id: str | None = None
    github_app_slug: str | None = None
    github_app_client_id: str | None = None
    github_app_client_secret: str | None = None
    github_app_private_key: str | None = None
    github_app_webhook_secret: str | None = None
    github_api_base_url: str = "https://api.github.com"
    # Conectar pelo código em github.com/login/device (04/12/2026): o Client ID (público) de um OAuth App com
    # "Enable Device Flow". Vazio: a tela de Integrações deixa colar o Client ID uma vez (fica no banco).
    github_oauth_client_id: str | None = None
    github_web_base_url: str = "https://github.com"

    governance_local_encryption_key: str | None = None
    production_secret_key_min_length: int = 32

    @model_validator(mode="after")
    def _validate_production_security(self) -> "Settings":
        if self.environment == "production":
            if self.secret_key == "change-me" or len(self.secret_key) < self.production_secret_key_min_length:
                raise ValueError("SECRET_KEY must be configured with a strong value in production.")
            if "*" in self.origins_list:
                raise ValueError("ALLOWED_ORIGINS cannot contain '*' in production.")
            if not self.governance_local_encryption_key:
                raise ValueError("GOVERNANCE_LOCAL_ENCRYPTION_KEY is required in production.")
        return self

    @property
    def github_app_configured(self) -> bool:
        return bool(self.github_app_id and self.github_app_private_key)

    @property
    def microsoft_login_ativo(self) -> bool:
        """Ligado no .env e completo. Sem isso, as rotas do login Microsoft respondem 404."""
        tenant = self.microsoft_tenant_id.strip()
        return bool(self.microsoft_login_ligado and _GUID.fullmatch(tenant) and self.microsoft_login_client_id.strip()
                    and self.microsoft_login_client_secret.get_secret_value().strip())

    @property
    def microsoft_janela_ativo(self) -> bool:
        """O login Microsoft ligado e o registro do Agent configurado: a janela da máquina oferece a conta do Windows."""
        return self.microsoft_login_ativo and bool(_GUID.fullmatch(self.microsoft_agent_client_id.strip()))

    @property
    def microsoft_login_retorno(self) -> str:
        """URI de retorno do login Microsoft (a mesma cadastrada no Entra). Nunca vem do cabeçalho Host."""
        return f"{self.backend_public_url.rstrip('/')}{self.api_v1_prefix}/auth/microsoft/retorno"

    @property
    def publicacao_faltando(self) -> list[str]:
        """O que falta (ou está fora do formato) no .env para a publicação assinada. Só nomes, nunca valores."""
        faltando = []
        if not _GUID.fullmatch(self.microsoft_tenant_id.strip()):
            faltando.append("MICROSOFT_TENANT_ID")
        if not self.microsoft_publicacao_client_id.strip():
            faltando.append("MICROSOFT_PUBLICACAO_CLIENT_ID")
        if not self.microsoft_publicacao_client_secret.get_secret_value().strip():
            faltando.append("MICROSOFT_PUBLICACAO_CLIENT_SECRET")
        if not _COFRE.fullmatch(self.publicacao_keyvault_url.strip()):
            faltando.append("PUBLICACAO_KEYVAULT_URL")
        for nome, valor in (("PUBLICACAO_CHAVE_AGENT", self.publicacao_chave_agent),
                            ("PUBLICACAO_CHAVE_CONTEUDO", self.publicacao_chave_conteudo)):
            if not _NOME_DE_CHAVE.fullmatch(valor.strip()):
                faltando.append(nome)
        if not _GUID.fullmatch(self.publicacao_oid_do_publicador.strip()):
            faltando.append("PUBLICACAO_OID_DO_PUBLICADOR")
        return faltando

    @property
    def publicacao_ativa(self) -> bool:
        """Tudo preenchido e no formato. Sem isso, as rotas que vão à Microsoft respondem 404."""
        return not self.publicacao_faltando

    @property
    def publicacao_retorno(self) -> str:
        """URI de retorno da publicação (cadastrada no registro "Publicação" do Entra)."""
        return f"{self.backend_public_url.rstrip('/')}{self.api_v1_prefix}/publicacao/microsoft/retorno"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_server}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def pasta_do_instalador_do_agent(self) -> str:
        if self.agent_instalador_dir.strip():
            return self.agent_instalador_dir.strip()
        return str(Path(__file__).resolve().parents[2] / "agent" / "instalador")

    @property
    def pasta_das_versoes_do_agent(self) -> str:
        if self.agent_versoes_dir.strip():
            return self.agent_versoes_dir.strip()
        return str(Path(__file__).resolve().parents[2] / "agent" / "versoes")

    @property
    def pasta_dos_runtimes(self) -> str:
        if self.agent_runtimes_dir.strip():
            return self.agent_runtimes_dir.strip()
        return str(Path(__file__).resolve().parents[2] / "agent" / "runtimes")

    @property
    def pasta_de_dados(self) -> Path:
        if self.portal_data_dir.strip():
            return Path(self.portal_data_dir).expanduser()
        return Path(self.local_storage_path).expanduser().resolve().parent

    @property
    def pasta_da_chave_do_portal(self) -> Path:
        """Onde fica a chave de conteúdo que assina no Portal: a do .env, senão a pasta padrão (que a tela pode
        preencher em Publicação e implantação › Instalar a chave)."""
        if self.publicacao_pasta_da_chave.strip():
            pasta = Path(self.publicacao_pasta_da_chave).expanduser()
            if pasta.is_absolute():
                return pasta
            # Relativa (ex.: local/chave-do-portal): a partir da raiz do repositório, onde fica local/; senão, da pasta
            # de onde a API roda (backend/), como antes.
            raiz = Path(__file__).resolve().parents[2] / pasta
            return raiz if raiz.exists() or not pasta.exists() else pasta
        return self.pasta_de_dados / "chave-do-portal"

    @property
    def pasta_dos_envios_de_dados(self) -> Path:
        return self.pasta_de_dados / "dados-enviados"

    @property
    def origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
