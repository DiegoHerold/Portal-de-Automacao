"""Contas do GitHub para importar automações (04/12/2026).

- Conta ligada pelo código (OAuth device flow): a pessoa clica em Conectar, o Portal pede um código ao
  GitHub e mostra; ela digita em github.com/login/device. O ``device_code`` fica só no banco, cifrado,
  e o Portal confere no ritmo que o GitHub mandou (``interval``). Deu certo: o token da pessoa fica
  cifrado (a mesma chave dos segredos) e a conta aparece na lista. Outra vez a mesma conta: troca o token.
- Client ID: ``GITHUB_OAUTH_CLIENT_ID`` no .env; sem ele, o colado na tela (tabela ``github_oauth_config``).
- Instalação do GitHub App (o caminho antigo) continua valendo.
- Token fine-grained (09/12/2026, a forma padrão): a pessoa cria no GitHub um token só de leitura (Contents:
  Read-only) nos repositórios escolhidos e cola na tela com um nome. O Portal confere com o GitHub de quem é e até
  quando vale, guarda cifrado e nunca devolve. Trocar o token mantém a conexão (e as automações ligadas a ela);
  desativar impede o uso sem apagar.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.github import device
from infrastructure.github.client import GithubApiError, GithubAppClient, GithubAppNotConfiguredError, GithubCredencial
from modules.catalog.infrastructure.orm.models import (
    CatalogAutomationSourceRecord,
    GithubDeviceFlowRecord,
    GithubIntegrationRecord,
    GithubOauthConfigRecord,
)
from modules.governance.infrastructure.encryption import LocalFernetSecretCipher

CLIENT_ID = re.compile(r"^[A-Za-z0-9._-]{8,100}$")


class ConexaoInvalida(ValueError):
    pass


class FluxoNaoEncontrado(LookupError):
    pass


class ConexaoDesativada(GithubAppNotConfiguredError):
    pass


@dataclass(frozen=True)
class ClientIdDoGithub:
    client_id: str | None
    origem: str | None  # "servidor" (.env) | "portal" (colado na tela) | None


def client_id(db: Session) -> ClientIdDoGithub:
    do_env = (get_settings().github_oauth_client_id or "").strip()
    if do_env:
        return ClientIdDoGithub(do_env, "servidor")
    registro = db.get(GithubOauthConfigRecord, 1)
    if registro is not None and registro.client_id:
        return ClientIdDoGithub(registro.client_id, "portal")
    return ClientIdDoGithub(None, None)


def salvar_client_id(db: Session, valor: str, user_id: int | None) -> ClientIdDoGithub:
    if (get_settings().github_oauth_client_id or "").strip():
        raise ConexaoInvalida("O Client ID está definido no servidor (GITHUB_OAUTH_CLIENT_ID) e vale mais que o da tela.")
    texto = str(valor or "").strip()
    if not CLIENT_ID.match(texto):
        raise ConexaoInvalida("Client ID inválido: copie o Client ID do OAuth App (letras, números, ponto, traço).")
    registro = db.get(GithubOauthConfigRecord, 1)
    if registro is None:
        db.add(GithubOauthConfigRecord(id=1, client_id=texto, updated_by_user_id=user_id))
    else:
        registro.client_id, registro.updated_by_user_id = texto, user_id
    db.flush()
    return ClientIdDoGithub(texto, "portal")


class ConexaoPeloCodigo:
    def __init__(self, db: Session, agora: Callable[[], datetime] | None = None) -> None:
        self.db = db
        self._agora = agora or (lambda: datetime.now(UTC))
        self._cifra = LocalFernetSecretCipher()

    def iniciar(self, user_id: int | None) -> dict[str, Any]:
        cid = client_id(self.db).client_id
        if not cid:
            raise ConexaoInvalida("Falta o Client ID do OAuth App do GitHub.")
        dados = device.pedir_codigo(cid)
        agora = self._agora()
        intervalo = max(int(dados.get("interval") or 5), 1)
        expira = agora + timedelta(seconds=int(dados["expires_in"]))
        fluxo = GithubDeviceFlowRecord(
            id=f"gdf_{secrets.token_hex(12)}", client_id=cid, device_code_encrypted=self._cifra.encrypt(str(dados["device_code"])),
            user_code=str(dados["user_code"])[:20], interval_s=intervalo, expires_at=expira, created_by_user_id=user_id,
        )
        self.db.add(fluxo)
        self.db.flush()
        return {"id": fluxo.id, "user_code": fluxo.user_code, "verification_uri": str(dados["verification_uri"]),
                "expires_in": int(dados["expires_in"]), "interval": intervalo, "expira_em": expira}

    def conferir(self, fluxo_id: str, user_id: int | None) -> dict[str, Any]:
        fluxo = self.db.get(GithubDeviceFlowRecord, fluxo_id, with_for_update=True)
        if fluxo is None or (fluxo.created_by_user_id is not None and user_id is not None and fluxo.created_by_user_id != user_id):
            raise FluxoNaoEncontrado("Pedido de código não encontrado. Comece de novo.")
        agora = self._agora()
        if fluxo.finished_at is not None:
            return self._resposta(fluxo)
        if fluxo.expires_at <= agora:
            return self._encerrar(fluxo, "vencido", agora)
        if fluxo.last_checked_at is not None and agora - fluxo.last_checked_at < timedelta(seconds=fluxo.interval_s):
            return {"situacao": "aguardando", "interval": fluxo.interval_s}  # cedo demais: não incomoda o GitHub
        fluxo.last_checked_at = agora
        dados = device.trocar(fluxo.client_id, self._cifra.decrypt(fluxo.device_code_encrypted))
        erro = dados.get("error")
        if erro == "authorization_pending":
            self.db.flush()
            return {"situacao": "aguardando", "interval": fluxo.interval_s}
        if erro == "slow_down":
            fluxo.interval_s = max(int(dados.get("interval") or 0), fluxo.interval_s + 5)
            self.db.flush()
            return {"situacao": "aguardando", "interval": fluxo.interval_s}
        if erro == "expired_token":
            return self._encerrar(fluxo, "vencido", agora)
        if erro == "access_denied":
            return self._encerrar(fluxo, "negado", agora)
        if erro or not dados.get("access_token"):
            self._encerrar(fluxo, "erro", agora)
            raise device.GithubDeviceError(str(erro or "sem_token"))
        token = str(dados["access_token"])
        conta = device.conta(token)
        integracao = self._guardar(conta, token, str(dados.get("scope") or ""), user_id, agora)
        fluxo.integration_id = integracao.id
        return self._encerrar(fluxo, "conectado", agora)

    def _guardar(self, conta: dict[str, Any], token: str, escopo: str, user_id: int | None, agora: datetime) -> GithubIntegrationRecord:
        login = str(conta["login"])[:200]
        registro = self.db.scalar(select(GithubIntegrationRecord).where(
            GithubIntegrationRecord.auth_kind == "oauth", GithubIntegrationRecord.account_login == login))
        if registro is None:
            registro = GithubIntegrationRecord(auth_kind="oauth", account_login=login)
            self.db.add(registro)
        registro.account_type = str(conta.get("type") or "User")[:30]
        registro.access_token_encrypted = self._cifra.encrypt(token)
        registro.token_scopes = escopo[:200] or None
        registro.connected_by_user_id = user_id
        registro.connected_at = agora
        registro.suspended_at = None
        self.db.flush()
        return registro

    def _encerrar(self, fluxo: GithubDeviceFlowRecord, resultado: str, agora: datetime) -> dict[str, Any]:
        fluxo.finished_at, fluxo.outcome = agora, resultado
        self.db.flush()
        return self._resposta(fluxo)

    def _resposta(self, fluxo: GithubDeviceFlowRecord) -> dict[str, Any]:
        situacao = fluxo.outcome or "erro"
        resposta: dict[str, Any] = {"situacao": situacao, "interval": fluxo.interval_s}
        if situacao == "conectado" and fluxo.integration_id is not None:
            registro = self.db.get(GithubIntegrationRecord, fluxo.integration_id)
            if registro is not None:
                resposta["conta"] = registro.account_login
        return resposta


def abrir(db: Session, integration_id: int) -> tuple[GithubAppClient, GithubCredencial]:
    """Cliente e credencial de uma integração: token (fine-grained ou da pessoa, OAuth) ou instalação do App."""
    registro = db.get(GithubIntegrationRecord, integration_id)
    if registro is None:
        raise LookupError("Integracao GitHub nao encontrada.")
    if registro.suspended_at is not None:
        raise ConexaoDesativada(f"A conexão {registro.nome or registro.account_login} está desativada: reative em "
                                "Configurações > Integrações > GitHub.")
    if registro.auth_kind in ("oauth", "token"):
        if not registro.access_token_encrypted:
            raise GithubAppNotConfiguredError("Conta GitHub sem token: conecte de novo.")
        token = LocalFernetSecretCipher().decrypt(registro.access_token_encrypted)
        return GithubAppClient(exigir_app=False), GithubCredencial(token=token)
    return GithubAppClient(), GithubCredencial(installation_id=registro.installation_id)


# -- token fine-grained (09/12/2026) -----------------------------------------------------------------------------------
TOKEN_FINE_GRAINED = re.compile(r"^github_pat_[A-Za-z0-9_]{20,255}$")
NOME = re.compile(r"^[^\x00-\x1f]{1,100}$")
VENCE_EM_BREVE = timedelta(days=15)


def _conferir_formato(token: str) -> str:
    texto = str(token or "").strip()
    if texto.startswith(("ghp_", "gho_", "ghu_", "ghs_")):
        raise ConexaoInvalida("Este é um token clássico, que dá acesso a todos os seus repositórios. Crie um token "
                              "fine-grained (começa com github_pat_) só com Contents: Read-only nos repositórios das "
                              "automações.")
    if not TOKEN_FINE_GRAINED.match(texto):
        raise ConexaoInvalida("Token inválido: cole o token fine-grained inteiro (começa com github_pat_).")
    return texto


def situacao(registro: GithubIntegrationRecord, agora: datetime | None = None) -> str:
    """ativa | vence_em_breve | vencida | falhou | desativada (o que a tela mostra de cada conexão)."""
    agora = agora or datetime.now(UTC)
    if registro.suspended_at is not None:
        return "desativada"
    if registro.token_expira_em is not None and registro.token_expira_em <= agora:
        return "vencida"
    if registro.validacao not in (None, "ok"):
        return "falhou"
    if registro.token_expira_em is not None and registro.token_expira_em <= agora + VENCE_EM_BREVE:
        return "vence_em_breve"
    return "ativa"


def descrever(db: Session, registro: GithubIntegrationRecord) -> dict[str, Any]:
    """A conexão para a tela, sem o token."""
    vinculadas = db.scalar(select(func.count()).select_from(CatalogAutomationSourceRecord).where(
        CatalogAutomationSourceRecord.integration_id == registro.id, CatalogAutomationSourceRecord.is_active.is_(True))) or 0
    return {
        "id": registro.id, "auth_kind": registro.auth_kind, "installation_id": registro.installation_id,
        "nome": registro.nome, "account_login": registro.account_login, "account_type": registro.account_type,
        "connected_at": registro.connected_at, "suspended_at": registro.suspended_at,
        "token_expira_em": registro.token_expira_em, "validada_em": registro.validada_em,
        "validacao": registro.validacao, "validacao_mensagem": registro.validacao_mensagem,
        "situacao": situacao(registro), "projetos_vinculados": int(vinculadas),
    }


class ConexaoPorToken:
    """Criar, conferir, trocar o token e desativar uma conexão por token fine-grained."""

    def __init__(self, db: Session, agora: Callable[[], datetime] | None = None) -> None:
        self.db = db
        self._agora = agora or (lambda: datetime.now(UTC))
        self._cifra = LocalFernetSecretCipher()

    def criar(self, nome: str, token: str, user_id: int | None) -> GithubIntegrationRecord:
        nome = self._nome(nome)
        texto = _conferir_formato(token)
        conta, repositorios = self._perguntar_ao_github(texto)
        registro = GithubIntegrationRecord(auth_kind="token", account_login=conta["login"][:200],
                                           account_type=conta["type"][:30], nome=nome)
        self.db.add(registro)
        self._gravar(registro, texto, conta, repositorios, user_id)
        return registro

    def trocar(self, integration_id: int, token: str, user_id: int | None) -> GithubIntegrationRecord:
        registro = self._do_tipo_token(integration_id)
        texto = _conferir_formato(token)
        conta, repositorios = self._perguntar_ao_github(texto)
        if conta["login"].lower() != registro.account_login.lower():
            raise ConexaoInvalida(f"O token novo é da conta {conta['login']}, e esta conexão é da conta "
                                  f"{registro.account_login}: as automações ligadas a ela perderiam o acesso. Crie o "
                                  "token na mesma conta ou faça uma conexão nova.")
        self._gravar(registro, texto, conta, repositorios, user_id)
        return registro

    def testar(self, integration_id: int) -> GithubIntegrationRecord:
        registro = self.db.get(GithubIntegrationRecord, integration_id)
        if registro is None:
            raise LookupError("Conexão não encontrada.")
        agora = self._agora()
        try:
            client, credencial = abrir(self.db, integration_id)
        except ConexaoDesativada:
            raise
        except GithubAppNotConfiguredError as exc:
            self._resultado(registro, "erro", str(exc), agora)
            return registro
        try:
            if credencial.token:
                conta = client.conferir_token(credencial.token)
                registro.token_expira_em = conta["expira_em"]
            quantos = len(client.list_repositories(credencial))
        except GithubApiError as exc:
            codigo = "token_invalido" if exc.status_code in (401, 403) else "erro"
            texto = ("O GitHub recusou o token: ele está errado, vencido ou foi revogado. Troque o token."
                     if codigo == "token_invalido" else f"O GitHub respondeu {exc.status_code}.")
            self._resultado(registro, codigo, texto, agora)
            return registro
        except httpx.HTTPError:
            self._resultado(registro, "sem_rede", "Sem resposta do GitHub: confira a internet do servidor do Portal.",
                            agora)
            return registro
        finally:
            client.close()
        if quantos == 0:
            self._resultado(registro, "sem_acesso", "O token não dá acesso a nenhum repositório: no GitHub, escolha os "
                            "repositórios das automações no token.", agora)
        else:
            self._resultado(registro, "ok", f"{quantos} repositório(s) com acesso.", agora)
        return registro

    def desativar(self, integration_id: int) -> GithubIntegrationRecord:
        registro = self._existente(integration_id)
        registro.suspended_at = registro.suspended_at or self._agora()
        self.db.flush()
        return registro

    def reativar(self, integration_id: int) -> GithubIntegrationRecord:
        registro = self._existente(integration_id)
        registro.suspended_at = None
        self.db.flush()
        return registro

    # -- partes ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _nome(nome: str) -> str:
        texto = " ".join(str(nome or "").split())
        if not NOME.match(texto):
            raise ConexaoInvalida("Dê um nome à conexão (até 100 caracteres), ex.: Automações da Biason.")
        return texto

    def _existente(self, integration_id: int) -> GithubIntegrationRecord:
        registro = self.db.get(GithubIntegrationRecord, integration_id)
        if registro is None:
            raise LookupError("Conexão não encontrada.")
        return registro

    def _do_tipo_token(self, integration_id: int) -> GithubIntegrationRecord:
        registro = self._existente(integration_id)
        if registro.auth_kind != "token":
            raise ConexaoInvalida("Só dá para trocar o token de uma conexão por token fine-grained.")
        return registro

    def _perguntar_ao_github(self, token: str) -> tuple[dict[str, Any], int]:
        client = GithubAppClient(exigir_app=False)
        try:
            conta = client.conferir_token(token)
            quantos = len(client.list_repositories(GithubCredencial(token=token)))
        except GithubApiError as exc:
            if exc.status_code in (401, 403):
                raise ConexaoInvalida("O GitHub recusou o token: ele está errado, vencido ou foi revogado.") from None
            raise ConexaoInvalida(f"O GitHub respondeu {exc.status_code} ao conferir o token.") from None
        except httpx.HTTPError:
            raise ConexaoInvalida("Sem resposta do GitHub: confira a internet do servidor do Portal.") from None
        finally:
            client.close()
        if not conta["login"]:
            raise ConexaoInvalida("O GitHub não disse de quem é o token.")
        return conta, quantos

    def _gravar(self, registro: GithubIntegrationRecord, token: str, conta: dict[str, Any], repositorios: int,
                user_id: int | None) -> None:
        agora = self._agora()
        registro.access_token_encrypted = self._cifra.encrypt(token)
        registro.token_scopes = None  # fine-grained não tem escopos; as permissões ficam no GitHub
        registro.token_expira_em = conta["expira_em"]
        registro.connected_by_user_id = user_id
        registro.connected_at = agora
        registro.suspended_at = None
        if repositorios == 0:
            self._resultado(registro, "sem_acesso", "O token não dá acesso a nenhum repositório: no GitHub, escolha os "
                            "repositórios das automações no token.", agora)
        else:
            self._resultado(registro, "ok", f"{repositorios} repositório(s) com acesso.", agora)

    def _resultado(self, registro: GithubIntegrationRecord, codigo: str, mensagem: str, agora: datetime) -> None:
        registro.validacao, registro.validacao_mensagem, registro.validada_em = codigo, mensagem[:300], agora
        self.db.flush()
