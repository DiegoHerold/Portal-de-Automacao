"""API da publicação assinada (Catalog, 27/11/2026). Regras em ``application/publicacao.py``; o login
Microsoft de novo é do Access (``application/reautenticacao_microsoft.py``).

Sempre (com login):
- ``GET /publicacao/automacoes/{id}`` (ver a automação) → estado da assinatura de cada versão.
- ``GET /publicacao/situacao`` (admin) → configurada?, raiz, declaração vigente, históricos.
- ``POST /publicacao/declaracao`` (admin, arquivo) → recebe a declaração assinada pela raiz.
- ``GET /publicacao/declaracao/pedidos/{id}`` (admin) → baixa o ``pedido-de-declaracao.json``.
- ``POST /publicacao/versoes/{id}/pedido-no-pc`` (publicar versões) → o que vai ser assinado (pedido fixo,
  24 h) e o ``documento`` (``pedido-de-assinatura.json``) para assinar no PC (``tools/publicacao``).
- ``POST /publicacao/versoes/{id}/assinatura`` (publicar versões, arquivo até 64 KB) → recebe o
  ``manifesto-assinado.json`` feito no PC, confere a cadeia inteira e publica. Recusa: 422 com ``motivo``
  fixo e ``codigo`` (o do contrato quando a cadeia recusa).

Só com a publicação configurada no ``.env`` (senão, 404):
- ``POST /publicacao/versoes/{id}/pedido`` (publicar versões) → o que vai ser assinado (pedido fixo, 10 min).
- ``POST /publicacao/versoes/{id}/assinar`` ``{pedido}`` (publicar versões) → ``{url}`` e o cookie do fluxo.
- ``POST /publicacao/declaracao/preparar`` (admin) → ``{url}`` e o cookie do fluxo.
- ``GET /publicacao/microsoft/retorno`` → a Microsoft volta aqui: assina (ou lê as chaves) e redireciona
  para a tela com o resultado no fragmento ``#`` (nunca na consulta: não vai a servidor nem a log).

O cookie do fluxo é ``HttpOnly; Secure; SameSite=Lax`` e só vai ao caminho do retorno. O access token do
Key Vault só existe dentro do retorno e é descartado ao sair. Limite por IP no início e no retorno.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any
from urllib.parse import quote, urlparse

from fastapi import APIRouter, Body, Depends, File, Request, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.config import Settings, get_settings
from infrastructure.database import get_db
from modules.access.api.authorization import ensure_automation_action
from modules.access.api.dependencies import get_current_user
from modules.access.application.login_microsoft import FLUXO, LimitePorOrigem, ProvedorIndisponivel
from modules.access.application.reautenticacao_microsoft import DECLARAR, PUBLICAR, ReautenticacaoMicrosoft
from modules.access.domain import AccessResourceNotFound, AuthorizationDenied, RoleSlug
from modules.catalog.application.publicacao import CofreIndisponivel, PublicacaoRecusadaNoPortal
from modules.catalog.domain import publicacao as dominio
from modules.shared.infrastructure.confianca import LIMITE_DECLARACAO

router = APIRouter(tags=["publicacao"])
log = logging.getLogger(__name__)

COOKIE = "portal_publicacao_fluxo"
SEM_CACHE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
LIMITES = {"inicio": LimitePorOrigem(10, 60), "retorno": LimitePorOrigem(20, 60)}
MUITAS_TENTATIVAS = "Muitas tentativas seguidas. Espere um minuto e tente de novo."
SEM_PERMISSAO = "sem_permissao"


def publicacao(db: Session, *, com_cofre: bool = False) -> Any:
    from modules.catalog.infrastructure import publicacao as fabrica

    return fabrica.montar_publicacao(db, com_cofre=com_cofre)


def reautenticacao(db: Session) -> ReautenticacaoMicrosoft:
    from modules.access.infrastructure import microsoft
    from modules.access.infrastructure.repositories.sqlalchemy_login_microsoft import SqlAlchemyLoginMicrosoft
    from modules.governance.infrastructure.adapters import build_governance_adapters

    settings = get_settings()
    return ReautenticacaoMicrosoft(SqlAlchemyLoginMicrosoft(db), microsoft.montar_provedor_de_publicacao(settings),
                                   build_governance_adapters(db).audit, settings.secret_key, settings.microsoft_tenant_id,
                                   settings.publicacao_retorno, settings.publicacao_oid_do_publicador)


def _ligada() -> None:
    if not get_settings().publicacao_ativa:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "A publicação assinada não está configurada neste Portal.")


LIGADA = [Depends(_ligada)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _ua(request: Request) -> str | None:
    return request.headers.get("user-agent")


def _permitido(grupo: str, request: Request) -> bool:
    return LIMITES[grupo].permitir(f"publicacao:{grupo}:{_ip(request) or '-'}")


def _json(conteudo: Any, status_code: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=jsonable_encoder(conteudo), headers=SEM_CACHE)


def _recusa(exc: PublicacaoRecusadaNoPortal) -> JSONResponse:
    return _json({"erro": exc.mensagem, **({"codigo": exc.codigo} if exc.codigo else {}),
                  **({"motivo": exc.motivo} if exc.motivo else {})}, exc.status)


def _admin(user: Any) -> bool:
    papel = getattr(user, "role", None)
    return getattr(papel, "slug", papel) == RoleSlug.ADMIN.value


def _so_admin(user: Any) -> None:
    if not _admin(user):
        raise http_error(status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED", "Só um administrador configura a publicação.")


def _automacao_da_versao(db: Session, version_id: int) -> int:
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

    versao = db.get(CatalogAutomationVersionRecord, version_id)
    if versao is None:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Versão não encontrada.")
    return int(versao.automation_id)


def _pessoa(db: Session, user_id: int | None) -> Any:
    """A pessoa do fluxo como o login a monta (papel, categorias e times), para conferir de novo a permissão."""
    from modules.access.infrastructure.adapters import build_access_adapters

    if user_id is None:
        return None
    access = build_access_adapters(db).access
    user = access.get_user_record(int(user_id))
    if user is not None:
        user.team_category_permissions = access.categorias_pelos_times(user.id)
    return user


def _pode_publicar(db: Session, user: Any, automation_id: int) -> bool:
    from modules.access.application.use_cases import PermissionChecker
    from modules.access.infrastructure.adapters import build_access_adapters

    if user is None:
        return False
    try:
        PermissionChecker(build_access_adapters(db).access).ensure_automation_action(user, automation_id, "can_approve")
        return True
    except (AuthorizationDenied, AccessResourceNotFound):
        return False


def _caminho_do_retorno(settings: Settings) -> str:
    return urlparse(settings.publicacao_retorno).path


def _com_cookie(url: str, vinculo: str, settings: Settings) -> JSONResponse:
    resposta = _json({"url": url})
    resposta.set_cookie(COOKIE, vinculo, max_age=int(FLUXO.total_seconds()), path=_caminho_do_retorno(settings),
                        secure=True, httponly=True, samesite="lax")
    return resposta


def _redirecionar(url: str, settings: Settings, apagar_cookie: bool = True) -> RedirectResponse:
    resposta = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER, headers={**SEM_CACHE, "Referrer-Policy": "no-referrer"})
    if apagar_cookie:
        resposta.delete_cookie(COOKIE, path=_caminho_do_retorno(settings), secure=True, httponly=True, samesite="lax")
    return resposta


def _fragmento(**partes: Any) -> str:
    return "&".join(f"{k}={quote(str(v), safe='')}" for k, v in partes.items() if v is not None)


# -- leitura ------------------------------------------------------------------------------------------
@router.get("/publicacao/automacoes/{automation_id}")
def estado_das_versoes(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    ensure_automation_action(db, user, automation_id, "can_view")
    estado = publicacao(db).estado_das_versoes(automation_id)
    estado["pode_publicar"] = _pode_publicar(db, user, automation_id)
    return _json(estado)


@router.get("/publicacao/situacao")
def situacao(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    _so_admin(user)
    settings = get_settings()
    dados = publicacao(db).situacao()
    # O Portal não lê a validade dos segredos no Entra: a data vem do .env, posta junto com o segredo.
    dados["segredos"] = {
        "login": _vencimento(settings.microsoft_login_ativo, settings.microsoft_login_segredo_vence_em),
        "publicacao": _vencimento(settings.publicacao_ativa, settings.microsoft_publicacao_segredo_vence_em),
    }
    return _json(dados)


def _vencimento(ligado: bool, valor: str) -> dict[str, Any]:
    """Data AAAA-MM-DD do .env → vence_em e dias que faltam (negativo: já venceu)."""
    texto = valor.strip()
    try:
        vence = date.fromisoformat(texto) if texto else None
    except ValueError:
        return {"ligado": ligado, "vence_em": None, "dias_restantes": None, "data_invalida": True}
    return {"ligado": ligado, "vence_em": vence.isoformat() if vence else None,
            "dias_restantes": None if vence is None else (vence - date.today()).days, "data_invalida": False}


# -- assinar uma versão --------------------------------------------------------------------------------
@router.post("/publicacao/versoes/{version_id}/pedido", dependencies=LIGADA)
def preparar_pedido(version_id: int, request: Request, db: Session = Depends(get_db),
                    user: Any = Depends(get_current_user)) -> JSONResponse:
    ensure_automation_action(db, user, _automacao_da_versao(db, version_id), "can_approve")
    try:
        previa = publicacao(db).preparar(version_id, int(user.id), _ip(request), _ua(request))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.rollback()
        return _recusa(exc)
    return _json(previa, 201)


@router.post("/publicacao/versoes/{version_id}/pedido-no-pc")
def preparar_pedido_no_pc(version_id: int, request: Request, db: Session = Depends(get_db),
                          user: Any = Depends(get_current_user)) -> JSONResponse:
    """Assinar no PC (sem Key Vault): o mesmo pedido, válido por 24 h, com o ``documento`` que a tela baixa."""
    ensure_automation_action(db, user, _automacao_da_versao(db, version_id), "can_approve")
    try:
        previa = publicacao(db).preparar(version_id, int(user.id), _ip(request), _ua(request), no_pc=True)
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.rollback()
        return _recusa(exc)
    return _json(previa, 201)


@router.post("/publicacao/versoes/{version_id}/assinatura")
def receber_assinatura(version_id: int, request: Request, arquivo: UploadFile = File(...), db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> JSONResponse:
    """O ``manifesto-assinado.json`` feito no PC (``tools/publicacao``): confere a cadeia e publica."""
    ensure_automation_action(db, user, _automacao_da_versao(db, version_id), "can_approve")
    conteudo = arquivo.file.read(dominio.LIMITE_DO_ENVELOPE_NO_PC + 1)
    if len(conteudo) > dominio.LIMITE_DO_ENVELOPE_NO_PC:
        return _json({"erro": "Arquivo grande demais para um manifesto assinado (até 64 KB)."}, 413)
    try:
        resultado = publicacao(db).receber_assinatura(version_id, conteudo, int(user.id), _ip(request), _ua(request))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a recusa fica na auditoria
        return _recusa(exc)
    return _json(resultado, 201)


@router.post("/publicacao/versoes/{version_id}/assinar", dependencies=LIGADA)
def assinar(version_id: int, request: Request, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> JSONResponse:
    ensure_automation_action(db, user, _automacao_da_versao(db, version_id), "can_approve")
    if not _permitido("inicio", request):
        return _json({"erro": MUITAS_TENTATIVAS}, 429)
    settings = get_settings()
    try:
        referencia = publicacao(db).iniciar(str(corpo.get("pedido") or ""), version_id, int(user.id))
        inicio = reautenticacao(db).iniciar(PUBLICAR, int(user.id), referencia, _ip(request), _ua(request))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.rollback()
        return _recusa(exc)
    except ProvedorIndisponivel:
        db.rollback()
        return _json({"erro": "Não foi possível falar com a Microsoft agora. Tente de novo.", "motivo": "provedor_indisponivel"}, 503)
    return _com_cookie(inicio.url, inicio.vinculo, settings)


# -- a volta da Microsoft ------------------------------------------------------------------------------
@router.get("/publicacao/microsoft/retorno", dependencies=LIGADA)
def retorno(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    settings = get_settings()
    frontend = settings.frontend_url.rstrip("/")
    if not _permitido("retorno", request):
        return _redirecionar(f"{frontend}/automations", settings, apagar_cookie=False)
    try:
        volta = reautenticacao(db).retorno(dict(request.query_params), request.cookies.get(COOKIE), _ip(request), _ua(request))
        if volta.finalidade == DECLARAR:
            destino = _declarar(db, volta, request, frontend)
        else:
            destino = _assinar(db, volta, request, frontend)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - a pessoa volta para a tela com um motivo, nunca vê um erro cru
        db.rollback()
        log.error("publicação: falha inesperada no retorno (%s)", type(exc).__name__)
        destino = f"{frontend}/automations"
    return _redirecionar(destino, settings)


def _assinar(db: Session, volta: Any, request: Request, frontend: str) -> str:
    caso = publicacao(db, com_cofre=volta.aceita)
    if not volta.aceita:
        resultado = caso.login_recusado(volta.referencia, volta.user_id, volta.motivo)
    else:
        pedido = caso.repo.pedido(volta.referencia) if volta.referencia else None
        automation_id = _automacao_do_pedido(db, pedido)
        if automation_id is not None and not _pode_publicar(db, _pessoa(db, volta.user_id), automation_id):
            resultado = caso.login_recusado(volta.referencia, volta.user_id, SEM_PERMISSAO)
        else:
            # O access token do Key Vault só passa ao cofre, dentro desta requisição; nada o guarda.
            resultado = caso.concluir(volta.referencia, volta.user_id, volta.token, volta.identidade.object_id,
                                      _ip(request), _ua(request))
    if resultado.automation_id is None:
        return f"{frontend}/automations"
    situacao = "assinada" if resultado.assinada else "recusada"
    return (f"{frontend}/automations/{resultado.automation_id}#tecnico&"
            + _fragmento(assinatura=situacao, motivo=resultado.motivo, codigo=resultado.codigo, versao=resultado.version_id))


def _automacao_do_pedido(db: Session, pedido: Any) -> int | None:
    if pedido is None:
        return None
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

    versao = db.get(CatalogAutomationVersionRecord, pedido.automation_version_id)
    return int(versao.automation_id) if versao is not None else None


def _declarar(db: Session, volta: Any, request: Request, frontend: str) -> str:
    base = f"{frontend}/settings#publicacao&"
    if not volta.aceita:
        return base + _fragmento(erro=volta.motivo)
    if not _admin(_pessoa(db, volta.user_id)):
        return base + _fragmento(erro=SEM_PERMISSAO)
    try:
        pedido = publicacao(db, com_cofre=True).preparar_declaracao(int(volta.user_id), volta.token, volta.identidade.object_id,
                                                                     _ip(request), _ua(request))
    except CofreIndisponivel:
        return base + _fragmento(erro=dominio.COFRE_INDISPONIVEL)
    return base + _fragmento(pedido=pedido)


# -- declaração de chaves ------------------------------------------------------------------------------
@router.post("/publicacao/declaracao/preparar", dependencies=LIGADA)
def preparar_declaracao(request: Request, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    _so_admin(user)
    if not _permitido("inicio", request):
        return _json({"erro": MUITAS_TENTATIVAS}, 429)
    try:
        inicio = reautenticacao(db).iniciar(DECLARAR, int(user.id), None, _ip(request), _ua(request))
        db.commit()
    except ProvedorIndisponivel:
        db.commit()  # a recusa fica na auditoria
        return _json({"erro": "Não foi possível falar com a Microsoft agora. Tente de novo.", "motivo": "provedor_indisponivel"}, 503)
    return _com_cookie(inicio.url, inicio.vinculo, get_settings())


@router.get("/publicacao/declaracao/pedidos/{pedido_id}")
def baixar_pedido_de_declaracao(pedido_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Response:
    _so_admin(user)
    try:
        documento = publicacao(db).pedido_de_declaracao(pedido_id)
    except PublicacaoRecusadaNoPortal as exc:
        return _recusa(exc)
    import json

    corpo = json.dumps(documento, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(corpo, media_type="application/json", headers={
        **SEM_CACHE, "Content-Disposition": 'attachment; filename="pedido-de-declaracao.json"'})


@router.post("/publicacao/declaracao")
def receber_declaracao(request: Request, arquivo: UploadFile = File(...), db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> JSONResponse:
    _so_admin(user)
    conteudo = arquivo.file.read(LIMITE_DECLARACAO + 1)
    if len(conteudo) > LIMITE_DECLARACAO:
        return _json({"erro": "Arquivo grande demais para uma declaração de chaves (até 64 KB)."}, 413)
    try:
        resultado = publicacao(db).receber_declaracao(conteudo, int(user.id), _ip(request), _ua(request))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a recusa fica na auditoria
        return _recusa(exc)
    return _json(resultado, 201 if resultado["situacao"] == "recebida" else 200)
