"""Contas do GitHub para importar automações (04/12/2026).

- Conta ligada pelo código (OAuth device flow): a pessoa clica em Conectar, o Portal pede um código ao
  GitHub e mostra; ela digita em github.com/login/device. O ``device_code`` fica só no banco, cifrado,
  e o Portal confere no ritmo que o GitHub mandou (``interval``). Deu certo: o token da pessoa fica
  cifrado (a mesma chave dos segredos) e a conta aparece na lista. Outra vez a mesma conta: troca o token.
- Client ID: ``GITHUB_OAUTH_CLIENT_ID`` no .env; sem ele, o colado na tela (tabela ``github_oauth_config``).
- Instalação do GitHub App (o caminho antigo) continua valendo.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.github import device
from infrastructure.github.client import GithubAppClient, GithubAppNotConfiguredError, GithubCredencial
from modules.catalog.infrastructure.orm.models import GithubDeviceFlowRecord, GithubIntegrationRecord, GithubOauthConfigRecord
from modules.governance.infrastructure.encryption import LocalFernetSecretCipher

CLIENT_ID = re.compile(r"^[A-Za-z0-9._-]{8,100}$")


class ConexaoInvalida(ValueError):
    pass


class FluxoNaoEncontrado(LookupError):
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
    """Cliente e credencial de uma integração: token da pessoa (OAuth) ou instalação do App."""
    registro = db.get(GithubIntegrationRecord, integration_id)
    if registro is None:
        raise LookupError("Integracao GitHub nao encontrada.")
    if registro.auth_kind == "oauth":
        if not registro.access_token_encrypted:
            raise GithubAppNotConfiguredError("Conta GitHub sem token: conecte de novo.")
        token = LocalFernetSecretCipher().decrypt(registro.access_token_encrypted)
        return GithubAppClient(exigir_app=False), GithubCredencial(token=token)
    return GithubAppClient(), GithubCredencial(installation_id=registro.installation_id)
