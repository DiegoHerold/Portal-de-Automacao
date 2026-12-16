"""Contas do GitHub para importar automações (Configurações > Integrações).

Conectar pelo código (04/12/2026, OAuth device flow, ``github_conexao.py``):
- ``GET /integrations/github/oauth`` → ``{configurado, origem, client_id}``.
- ``PUT /integrations/github/oauth`` ``{client_id}``: guarda o Client ID colado na tela (.env vale mais: 409).
- ``POST /integrations/github/device/inicio`` → ``{id, user_code, verification_uri, expires_in, interval, expira_em}``.
- ``POST /integrations/github/device/{id}/conferir`` → ``{situacao: aguardando|conectado|vencido|negado, interval, conta?}``.
GitHub App (caminho antigo): ``POST /connect`` e ``GET /callback``.

Token fine-grained (09/12/2026, a forma padrão; o token nunca volta nas respostas):
- ``POST /integrations/github/token`` ``{nome, token}`` → 201, a conexão (conferida no GitHub).
- ``PUT /integrations/github/{id}/token`` ``{token}``: troca o token (mesma conta); as automações continuam ligadas.
- ``POST /integrations/github/{id}/testar``, ``/desativar`` e ``/reativar``.
- ``DELETE /integrations/github/{id}``: 409 se alguma automação usa a conexão (desative em vez de apagar).
- ``GET /integrations/github/{id}/repositories/{owner}/{repository}/tags`` → ``[{nome, commit}]``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.database import get_db
from infrastructure.github import cache as cache_do_github
from infrastructure.github.client import GithubApiError, GithubAppClient, GithubAppNotConfiguredError, GithubCredencial
from infrastructure.github.device import GithubDeviceError
from modules.access.api.dependencies import get_current_user
from modules.access.application.use_cases import PermissionChecker
from modules.access.domain import AuthorizationDenied
from modules.access.infrastructure.adapters import build_access_adapters
from modules.access.infrastructure.authentication import JwtTokenIssuer
from modules.catalog.api.schemas import (
    AutomationImportPreview,
    GithubConnectResponse,
    GithubDiscoverRequest,
    GithubImportRequest,
    GithubIntegrationResponse,
    GithubRepositoryResponse,
)
from modules.catalog.infrastructure import github_conexao, github_recusas
from modules.catalog.infrastructure.import_packaging import AutomationImportPackagingError, CatalogImportPackagingService
from modules.catalog.infrastructure.orm.models import GithubIntegrationRecord

router = APIRouter()


@router.get("", response_model=list[GithubIntegrationResponse])
def list_integrations(
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> list[GithubIntegrationResponse]:
    _ensure_admin_or_manager(db, user)
    records = db.scalars(select(GithubIntegrationRecord).order_by(GithubIntegrationRecord.account_login)).all()
    return [GithubIntegrationResponse(**github_conexao.descrever(db, record)) for record in records]


@router.post("/token", status_code=201, response_model=GithubIntegrationResponse)
def conectar_por_token(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> GithubIntegrationResponse:
    _ensure_admin_or_manager(db, user)
    try:
        registro = github_conexao.ConexaoPorToken(db).criar(str(corpo.get("nome") or ""), str(corpo.get("token") or ""),
                                                           int(user.id))
    except github_conexao.ConexaoInvalida as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return GithubIntegrationResponse(**github_conexao.descrever(db, registro))


@router.put("/{integration_id}/token", response_model=GithubIntegrationResponse)
def trocar_token(integration_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                 user: Any = Depends(get_current_user)) -> GithubIntegrationResponse:
    _ensure_admin_or_manager(db, user)
    try:
        registro = github_conexao.ConexaoPorToken(db).trocar(integration_id, str(corpo.get("token") or ""), int(user.id))
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except github_conexao.ConexaoInvalida as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.commit()
    return GithubIntegrationResponse(**github_conexao.descrever(db, registro))


@router.post("/{integration_id}/testar", response_model=GithubIntegrationResponse)
def testar_conexao(integration_id: int, db: Session = Depends(get_db),
                   user: Any = Depends(get_current_user)) -> GithubIntegrationResponse:
    return _acao_na_conexao(db, user, integration_id, "testar")


@router.post("/{integration_id}/desativar", response_model=GithubIntegrationResponse)
def desativar_conexao(integration_id: int, db: Session = Depends(get_db),
                      user: Any = Depends(get_current_user)) -> GithubIntegrationResponse:
    return _acao_na_conexao(db, user, integration_id, "desativar")


@router.post("/{integration_id}/reativar", response_model=GithubIntegrationResponse)
def reativar_conexao(integration_id: int, db: Session = Depends(get_db),
                     user: Any = Depends(get_current_user)) -> GithubIntegrationResponse:
    return _acao_na_conexao(db, user, integration_id, "reativar")


def _acao_na_conexao(db: Session, user: Any, integration_id: int, acao: str) -> GithubIntegrationResponse:
    _ensure_admin_or_manager(db, user)
    conexao = github_conexao.ConexaoPorToken(db)
    acoes = {"testar": conexao.testar, "desativar": conexao.desativar, "reativar": conexao.reativar}
    try:
        registro = acoes[acao](integration_id)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except github_conexao.ConexaoDesativada as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.commit()
    return GithubIntegrationResponse(**github_conexao.descrever(db, registro))


@router.get("/oauth")
def oauth_config(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _ensure_admin_or_manager(db, user)
    atual = github_conexao.client_id(db)
    return {"configurado": bool(atual.client_id), "origem": atual.origem, "client_id": atual.client_id}


@router.put("/oauth")
def salvar_oauth_config(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                        user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _ensure_admin_or_manager(db, user)
    try:
        atual = github_conexao.salvar_client_id(db, str(corpo.get("client_id") or ""), int(user.id))
    except github_conexao.ConexaoInvalida as exc:
        db.rollback()
        definido_no_servidor = bool((get_settings().github_oauth_client_id or "").strip())
        raise HTTPException(status_code=409 if definido_no_servidor else 422, detail=str(exc)) from exc
    db.commit()
    return {"configurado": True, "origem": atual.origem, "client_id": atual.client_id}


@router.post("/device/inicio")
def device_inicio(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _ensure_admin_or_manager(db, user)
    try:
        resposta = github_conexao.ConexaoPeloCodigo(db).iniciar(int(user.id))
    except github_conexao.ConexaoInvalida as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GithubDeviceError as exc:
        db.rollback()
        raise HTTPException(status_code=502 if exc.codigo == "sem_rede" else 422, detail=str(exc)) from exc
    db.commit()
    return resposta


@router.post("/device/{fluxo_id}/conferir")
def device_conferir(fluxo_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _ensure_admin_or_manager(db, user)
    try:
        resposta = github_conexao.ConexaoPeloCodigo(db).conferir(fluxo_id[:40], int(user.id))
    except github_conexao.FluxoNaoEncontrado as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except GithubDeviceError as exc:
        db.commit()  # o pedido fica encerrado com o erro
        raise HTTPException(status_code=502 if exc.codigo == "sem_rede" else 422, detail=str(exc)) from exc
    db.commit()
    return resposta


@router.post("/connect", response_model=GithubConnectResponse)
def connect(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> GithubConnectResponse:
    _ensure_admin_or_manager(db, user)
    client = _client_or_400()
    state = JwtTokenIssuer().create_access_token(str(user.id))
    try:
        install_url = client.install_url()
    except GithubAppNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        client.close()
    return GithubConnectResponse(install_url=f"{install_url}?state={state}")


@router.get("/callback")
def callback(
    installation_id: int = Query(...),
    setup_action: str = Query(default="install"),
    state: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    settings = get_settings()
    frontend_target = f"{settings.frontend_url}/settings/integrations"
    try:
        client = _client_or_400()
    except HTTPException:
        return RedirectResponse(url=f"{frontend_target}?github=error&reason=not_configured")

    if setup_action == "request":
        client.close()
        return RedirectResponse(url=f"{frontend_target}?github=pending")

    try:
        installation = client.get_installation(installation_id)
    except GithubApiError as exc:
        client.close()
        return RedirectResponse(url=f"{frontend_target}?github=error&reason={exc.status_code}")
    finally:
        client.close()

    connected_by_user_id = None
    if state:
        try:
            connected_by_user_id = int(JwtTokenIssuer().decode_access_token(state)["sub"])
        except Exception:
            connected_by_user_id = None

    account = installation.get("account", {})
    existing = db.scalar(select(GithubIntegrationRecord).where(GithubIntegrationRecord.installation_id == installation_id))
    if existing:
        existing.account_login = account.get("login", existing.account_login)
        existing.suspended_at = None
        db.add(existing)
    else:
        db.add(
            GithubIntegrationRecord(
                auth_kind="app",
                installation_id=installation_id,
                account_login=account.get("login", "unknown"),
                account_type=account.get("type", "User"),
                connected_by_user_id=connected_by_user_id,
                connected_at=datetime.now(UTC),
            )
        )
    db.commit()
    return RedirectResponse(url=f"{frontend_target}?github=connected")


@router.delete("/{integration_id}", status_code=204, response_model=None)
def disconnect(integration_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> None:
    _ensure_admin_or_manager(db, user)
    integration = db.get(GithubIntegrationRecord, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integracao nao encontrada.")
    vinculadas = github_conexao.descrever(db, integration)["projetos_vinculados"]
    if vinculadas:
        raise HTTPException(status_code=409, detail=f"{vinculadas} automação(ões) publicam por esta conexão: desative "
                                                    "em vez de apagar, ou troque o token.")
    db.delete(integration)
    db.commit()


@router.get("/{integration_id}/repositories", response_model=list[GithubRepositoryResponse])
def list_repositories(
    integration_id: int,
    atualizar: bool = False,
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> list[GithubRepositoryResponse]:
    """Os repositórios que o token vê. 16/12/2026 (ADR-077): a resposta fica 2 min na memória curta do GitHub;
    ``?atualizar=1`` pergunta de novo."""
    _ensure_admin_or_manager(db, user)
    repos = _perguntar(db, integration_id, "repositorios", cache_do_github.REPOSITORIOS, atualizar,
                       lambda client, credencial: client.list_repositories(credencial), o_que="os repositórios")
    return [GithubRepositoryResponse(**repo.__dict__) for repo in repos]


@router.get("/{integration_id}/repositories/{owner}/{repository}/branches", response_model=list[str])
def list_branches(
    integration_id: int,
    owner: str,
    repository: str,
    atualizar: bool = False,
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> list[str]:
    _ensure_admin_or_manager(db, user)
    return _perguntar(db, integration_id, ("ramos", owner.lower(), repository.lower()), cache_do_github.RAMOS,
                      atualizar, lambda client, credencial: client.list_branches(credencial, owner, repository))


@router.get("/{integration_id}/repositories/{owner}/{repository}/tags")
def list_tags(integration_id: int, owner: str, repository: str, atualizar: bool = False, db: Session = Depends(get_db),
              user: Any = Depends(get_current_user)) -> list[dict[str, str]]:
    _ensure_admin_or_manager(db, user)
    return _perguntar(db, integration_id, ("tags", owner.lower(), repository.lower()), cache_do_github.TAGS,
                      atualizar, lambda client, credencial: client.list_tags(credencial, owner, repository))


def _perguntar(db: Session, integration_id: int, o_que_guardar: Any, validade: float, atualizar: bool,
               perguntar: Any, *, o_que: str = "este repositório") -> Any:
    """Pergunta ao GitHub pela conexão (ou pega da memória curta, por credencial) e traduz a recusa: token recusado
    não vira 401 (que tiraria a pessoa do Portal), limite atingido diz quando volta."""
    client, credencial = _abrir_or_http(db, integration_id)
    chave = (cache_do_github.impressao(credencial), *(o_que_guardar if isinstance(o_que_guardar, tuple)
                                                       else (o_que_guardar,)))
    try:
        return cache_do_github.lembrar(chave, validade, lambda: perguntar(client, credencial), atualizar=atualizar)
    except GithubApiError as exc:
        raise github_recusas.recusa_do_github(exc, o_que=o_que).http() from exc
    except httpx.HTTPError as exc:
        raise github_recusas.sem_resposta().http() from exc
    finally:
        client.close()


@router.post("/{integration_id}/repositories/{owner}/{repository}/discover", response_model=list[AutomationImportPreview])
def discover(
    integration_id: int,
    owner: str,
    repository: str,
    payload: GithubDiscoverRequest,
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> list[AutomationImportPreview]:
    _ensure_admin_or_manager(db, user)
    try:
        previews = CatalogImportPackagingService(db).discover_github(integration_id, owner, repository, payload.branch)
    except GithubAppNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AutomationImportPackagingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GithubApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return [AutomationImportPreview.model_validate(preview) for preview in previews]


@router.post("/{integration_id}/import", response_model=list[AutomationImportPreview])
def import_selected(
    integration_id: int,
    payload: GithubImportRequest,
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> list[AutomationImportPreview]:
    _ensure_admin_or_manager(db, user)
    try:
        service = CatalogImportPackagingService(db)
        previews = [
            service.stage_github_import(integration_id, payload.owner, payload.repository, payload.branch, manifest_path, user)
            for manifest_path in payload.manifest_paths
        ]
    except GithubAppNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AutomationImportPackagingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GithubApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return [AutomationImportPreview.model_validate(preview) for preview in previews]


def _client_or_400() -> GithubAppClient:
    try:
        return GithubAppClient()
    except GithubAppNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _abrir_or_http(db: Session, integration_id: int) -> tuple[GithubAppClient, GithubCredencial]:
    try:
        return github_conexao.abrir(db, integration_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Integracao nao encontrada.") from exc
    except github_conexao.ConexaoDesativada as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GithubAppNotConfiguredError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _ensure_admin_or_manager(db: Session, user: Any) -> None:
    try:
        PermissionChecker(build_access_adapters(db).access).ensure_permission(user, "automacoes.gerenciar")
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
