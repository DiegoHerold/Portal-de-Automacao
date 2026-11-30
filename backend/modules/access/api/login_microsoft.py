"""API do login com conta Microsoft (27/11/2026). Regras em ``application/login_microsoft.py``.

Sempre: ``GET /auth/opcoes`` → ``{"microsoft": bool}`` (a tela de login mostra o botão).
Só com ``MICROSOFT_LOGIN_LIGADO=true`` e o registro completo no ``.env`` (senão, 404):
- ``POST /auth/microsoft/inicio`` ``{destino?}`` → ``{url}`` e o cookie do fluxo.
- ``POST /auth/microsoft/ligar`` (com login) → ``{url}`` e o cookie do fluxo.
- ``GET /auth/microsoft/retorno`` → a Microsoft volta aqui; redireciona para a tela
  (``/login/microsoft#c=...`` ou ``#erro=<motivo>``; ligar: ``/settings?microsoft=...#conta``).
- ``POST /auth/microsoft/troca`` ``{c}`` → a mesma sessão do login por senha, e o ``destino``.
- ``GET /auth/microsoft/conta`` (com login) → ``{ligada, desde}``.
Quem gerencia usuários: ``DELETE /users/{id}/microsoft`` desliga a conta Microsoft da pessoa.

O cookie do fluxo é ``HttpOnly; Secure; SameSite=Lax`` e só vai ao caminho do retorno. O código de
troca vai no fragmento ``#`` (o navegador não o manda a servidor nem a log). Limite por IP no início,
no retorno e na troca.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Body, Depends, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.config import Settings, get_settings
from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.access.api.dependencies import get_current_user
from modules.access.application.login_microsoft import (
    CONTA_INATIVA,
    ESTADO_INVALIDO,
    FLUXO,
    PROVEDOR_INDISPONIVEL,
    SEM_VINCULO,
    DestinoInvalido,
    Inicio,
    JaLigada,
    LimitePorOrigem,
    LoginMicrosoft,
    NaoPodeLigar,
    ProvedorIndisponivel,
    TrocaInvalida,
)

router = APIRouter(tags=["access"])
log = logging.getLogger(__name__)

COOKIE = "portal_microsoft_fluxo"
SEM_CACHE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
LIMITES = {"inicio": LimitePorOrigem(10, 60), "retorno": LimitePorOrigem(20, 60), "troca": LimitePorOrigem(20, 60)}
MUITAS_TENTATIVAS = "Muitas tentativas seguidas. Espere um minuto e tente de novo."
MENSAGENS = {
    ESTADO_INVALIDO: "O login com a Microsoft venceu ou já foi usado. Entre de novo.",
    SEM_VINCULO: "Esta conta Microsoft não está ligada a ninguém no Portal. Entre com e-mail e senha e ligue a conta em Configurações.",
    CONTA_INATIVA: "Sua conta no Portal está inativa. Fale com quem gerencia os usuários.",
}


def login_microsoft(db: Session) -> LoginMicrosoft:
    from modules.access.api.acesso import acesso
    from modules.access.infrastructure import microsoft
    from modules.access.infrastructure.repositories.sqlalchemy_login_microsoft import SqlAlchemyLoginMicrosoft
    from modules.governance.infrastructure.adapters import build_governance_adapters

    settings = get_settings()
    return LoginMicrosoft(SqlAlchemyLoginMicrosoft(db), microsoft.montar_provedor(settings), acesso(db),
                          build_governance_adapters(db).audit, settings.secret_key, settings.microsoft_tenant_id,
                          settings.microsoft_login_retorno, ligar_pelo_email=settings.microsoft_ligar_pelo_email)


def _ligado() -> None:
    """Dependência das rotas /auth/microsoft: desligado, 404 (antes até de conferir o login)."""
    if not get_settings().microsoft_login_ativo:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Login com conta Microsoft desligado.")


LIGADO = [Depends(_ligado)]


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _permitido(grupo: str, request: Request) -> bool:
    return LIMITES[grupo].permitir(f"{grupo}:{_ip(request) or '-'}")


def _json(conteudo: Any, status_code: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=jsonable_encoder(conteudo), headers=SEM_CACHE)


def _caminho_do_retorno(settings: Settings) -> str:
    return urlparse(settings.microsoft_login_retorno).path


def _com_cookie(inicio: Inicio, settings: Settings) -> JSONResponse:
    resposta = _json({"url": inicio.url})
    resposta.set_cookie(COOKIE, inicio.vinculo, max_age=int(FLUXO.total_seconds()), path=_caminho_do_retorno(settings),
                        secure=True, httponly=True, samesite="lax")
    return resposta


def _avisar_se_outro_nome(request: Request, settings: Settings) -> None:
    """O cookie do fluxo é do nome por onde a tela fala com a API; a Microsoft volta pelo nome de
    BACKEND_PUBLIC_URL. Nomes diferentes: o retorno nunca vê o cookie (só o aviso no log)."""
    usado, publico = (request.url.hostname or "").lower(), (urlparse(settings.backend_public_url).hostname or "").lower()
    if usado and publico and usado != publico:
        log.warning("login Microsoft: a tela usa a API por %s, mas o retorno é por %s (BACKEND_PUBLIC_URL); "
                    "o cookie do fluxo não chega ao retorno", usado, publico)


def _iniciar(request: Request, db: Session, acao: Any) -> JSONResponse:
    settings = get_settings()
    if not _permitido("inicio", request):
        return _json({"erro": MUITAS_TENTATIVAS}, 429)
    _avisar_se_outro_nome(request, settings)
    try:
        inicio = acao(login_microsoft(db))
        db.commit()
    except DestinoInvalido:
        db.rollback()
        return _json({"erro": "Destino fora do Portal."}, 422)
    except NaoPodeLigar as exc:
        db.rollback()
        return _json({"erro": str(exc)}, 403)
    except JaLigada as exc:
        db.rollback()
        return _json({"erro": str(exc)}, 409)
    except ProvedorIndisponivel:
        db.commit()  # a recusa fica na auditoria
        return _json({"erro": "Não foi possível falar com a Microsoft agora. Tente de novo ou entre com e-mail e senha.",
                      "motivo": PROVEDOR_INDISPONIVEL}, 503)
    return _com_cookie(inicio, settings)


@router.get("/auth/opcoes")
def opcoes() -> JSONResponse:
    return _json({"microsoft": get_settings().microsoft_login_ativo})


@router.post("/auth/microsoft/inicio", dependencies=LIGADO)
def inicio(request: Request, corpo: dict[str, Any] | None = Body(None), db: Session = Depends(get_db)) -> JSONResponse:
    destino = (corpo or {}).get("destino")
    return _iniciar(request, db, lambda caso: caso.iniciar(destino, _ip(request), request.headers.get("user-agent")))


@router.post("/auth/microsoft/ligar", dependencies=LIGADO)
def ligar(request: Request, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    return _iniciar(request, db, lambda caso: caso.iniciar_ligacao(int(user.id), _ip(request), request.headers.get("user-agent")))


@router.get("/auth/microsoft/retorno", dependencies=LIGADO)
def retorno(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    settings = get_settings()
    frontend = settings.frontend_url.rstrip("/")
    if not _permitido("retorno", request):
        return _redirecionar(f"{frontend}/login/microsoft#erro=limite", settings, apagar_cookie=False)
    try:
        resultado = login_microsoft(db).retorno(dict(request.query_params), request.cookies.get(COOKIE), _ip(request),
                                                request.headers.get("user-agent"))
        db.commit()
    except Exception as exc:  # noqa: BLE001 - a pessoa volta para a tela com um motivo, nunca vê um erro cru
        db.rollback()
        log.error("login Microsoft: falha inesperada no retorno (%s)", type(exc).__name__)
        return _redirecionar(f"{frontend}/login/microsoft#erro={PROVEDOR_INDISPONIVEL}", settings)
    if resultado.finalidade == "ligar":
        return _redirecionar(f"{frontend}/settings?microsoft={resultado.motivo or 'ligada'}#conta", settings)
    if resultado.codigo:
        return _redirecionar(f"{frontend}/login/microsoft#c={resultado.codigo}", settings)
    return _redirecionar(f"{frontend}/login/microsoft#erro={resultado.motivo}", settings)


def _redirecionar(url: str, settings: Settings, apagar_cookie: bool = True) -> RedirectResponse:
    resposta = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER, headers={**SEM_CACHE, "Referrer-Policy": "no-referrer"})
    if apagar_cookie:
        resposta.delete_cookie(COOKIE, path=_caminho_do_retorno(settings), secure=True, httponly=True, samesite="lax")
    return resposta


@router.post("/auth/microsoft/troca", dependencies=LIGADO)
def troca(request: Request, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db)) -> JSONResponse:
    if not _permitido("troca", request):
        return _json({"erro": MUITAS_TENTATIVAS}, 429)
    try:
        sessao = login_microsoft(db).trocar(str(corpo.get("c") or ""), _ip(request), request.headers.get("user-agent"))
        db.commit()
    except TrocaInvalida as exc:
        db.commit()  # o código usado e a recusa ficam gravados
        return _json({"erro": MENSAGENS[exc.motivo], "motivo": exc.motivo}, 410 if exc.motivo == ESTADO_INVALIDO else 403)
    return _json(sessao)


@router.get("/auth/microsoft/conta", dependencies=LIGADO)
def conta(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    return _json(login_microsoft(db).conta(int(user.id)))


@router.delete("/users/{user_id}/microsoft", dependencies=[Depends(precisa("usuarios.gerenciar"))])
def desligar(user_id: int, request: Request, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    """Funciona mesmo com o login Microsoft desligado: só tira o vínculo."""
    try:
        desligada = login_microsoft(db).desligar(user_id, int(user.id), _ip(request), request.headers.get("user-agent"))
        db.commit()
    except LookupError as exc:
        db.rollback()
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", str(exc)) from exc
    return _json({"desligada": desligada})
