"""API da publicação assinada (Catalog, 27/11/2026). Regras em ``application/publicacao.py``; o login
Microsoft de novo é do Access (``application/reautenticacao_microsoft.py``).

Sempre (com login):
- ``GET /publicacao/automacoes/{id}`` (ver a automação) → estado da assinatura de cada versão.
- ``GET /publicacao/situacao`` (admin) → configurada?, raiz, declaração vigente, históricos.
- ``POST /publicacao/declaracao`` (admin, arquivo) → recebe a declaração assinada pela raiz.
- ``GET /publicacao/declaracao/pedidos/{id}`` (admin) → baixa o ``pedido-de-declaracao.json``.
- ``POST /publicacao/versoes/{id}/pedido-no-pc`` (publicar versões) → o que vai ser assinado (pedido fixo,
  24 h) e o ``documento`` (``pedido-de-assinatura.json``) para assinar no PC (``tools/publicacao``).
- ``POST /publicacao/chave-do-portal`` (admin) ``{chave, senha}`` → instala a chave de conteúdo que assina no Portal
  (15/12/2026), conferida contra a senha e a declaração vigente.
- ``POST /publicacao/versoes/{id}/assinatura`` (publicar versões, arquivo até 64 KB) → recebe o
  ``manifesto-assinado.json`` feito no PC, confere a cadeia inteira e publica. Recusa: 422 com ``motivo``
  fixo e ``codigo`` (o do contrato quando a cadeia recusa).
- ``POST /publicacao/assinar-no-portal`` ``{versoes: [id], senha, pedidos?: {id: pedido}}`` (publicar cada versão; Agent
  0.5.0, ADR-066; ``pedidos``: o pedido de ``pedido-no-pc`` que a tela mostrou, para o hash conferido ser o assinado) →
  assina com a chave de conteúdo do Portal (``PUBLICACAO_PASTA_DA_CHAVE``) e uma senha só para o conjunto, cada
  versão pelo mesmo caminho do envelope do PC: ``200 {key_id, assinadas, recusadas, versoes: [{versao_id,
  situacao, ...}]}``. Recusas antes de assinar: ``404 SEM_CHAVE_NO_PORTAL``, ``409 CHAVE_DESCONHECIDA`` (a
  declaração vigente não tem a chave), ``422 SENHA_INCORRETA``, ``429 MUITAS_TENTATIVAS`` (5 erradas em 15 min por
  pessoa). Nenhuma resposta de erro devolve a senha (api/errors.py não ecoa o que chegou).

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
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.config import Settings, get_settings
from infrastructure.database import get_db
from modules.access.api.authorization import ensure_automation_action, ensure_permission
from modules.access.api.dependencies import get_current_user
from modules.access.application.login_microsoft import FLUXO, LimitePorOrigem, ProvedorIndisponivel
from modules.access.application.reautenticacao_microsoft import DECLARAR, PUBLICAR, ReautenticacaoMicrosoft
from modules.access.domain import AccessResourceNotFound, AuthorizationDenied, RoleSlug
from modules.catalog.application.publicacao import CofreIndisponivel, PublicacaoRecusadaNoPortal
from modules.catalog.domain import publicacao as dominio
from modules.fleet.infrastructure import preparos
from modules.governance.domain.audit import AuditEvent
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
    servico = publicacao(db)
    if servico.importar_declaracao_local():  # a declaração deixada em local/: recebida sem pedir na tela
        db.commit()
    estado = servico.estado_das_versoes(automation_id)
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
                    user: Any = Depends(get_current_user), revisar_envio: bool = False) -> JSONResponse:
    ensure_automation_action(db, user, _automacao_da_versao(db, version_id), "can_approve")
    try:
        caso = publicacao(db)
        previa = caso.preparar(version_id, int(user.id), _ip(request), _ua(request))
        if revisar_envio:
            ensure_permission(db, user, "maquinas.gerenciar")
            previa["python_revisado"] = caso.revisar_para_envio(version_id, previa["manifesto"])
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


@router.post("/publicacao/assinar-no-portal")
def assinar_no_portal(request: Request, corpo: Any = Body(None), db: Session = Depends(get_db),
                      user: Any = Depends(get_current_user)) -> JSONResponse:
    """Agent 0.5.0 (ADR-066): uma senha assina o conjunto de versões com a chave do Portal. Síncrona de propósito: abrir
    a chave (PBKDF2 de 600 mil voltas) e o banco não podem travar o laço de eventos. O erro de validação do Portal não
    devolve o que chegou (api/errors.py), e esta rota nunca põe a senha na resposta nem no log."""
    versoes = corpo.get("versoes") if isinstance(corpo, dict) else None
    senha = corpo.get("senha") if isinstance(corpo, dict) else None
    pedidos = corpo.get("pedidos") if isinstance(corpo, dict) else None
    if (not isinstance(versoes, list) or not all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in versoes)
            or not isinstance(senha, str) or not senha
            or (pedidos is not None and not (isinstance(pedidos, dict)
                                             and all(k.isdigit() and isinstance(v, str) for k, v in pedidos.items())))):
        return _json({"erro": "Envie {versoes: [id da versão], senha, pedidos?: {versão: pedido}}."}, 422)
    for automation_id in {_automacao_da_versao(db, v) for v in versoes}:
        ensure_automation_action(db, user, automation_id, "can_approve")
    try:
        resultado = publicacao(db).assinar_no_portal(versoes, senha, int(user.id), _ip(request), _ua(request),
                                                     pedidos={int(k): v for k, v in (pedidos or {}).items()})
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a senha recusada fica na auditoria (sem o valor)
        return _recusa(exc)
    finally:
        senha = corpo = None  # noqa: F841 - não guardar a senha além do pedido
    return _json(resultado)


@router.post("/publicacao/chave-do-portal")
def instalar_chave_do_portal(request: Request, corpo: Any = Body(None), db: Session = Depends(get_db),
                             user: Any = Depends(get_current_user)) -> JSONResponse:
    """15/12/2026 (admin): instala a chave de conteúdo que assina no Portal, pela tela, quando ele ainda não tem
    (``{chave: <PEM da privada cifrada>, senha}``). O Portal confere a senha e a declaração vigente e grava na pasta da
    chave (``PUBLICACAO_PASTA_DA_CHAVE`` ou ``<pasta de dados>/chave-do-portal``). A senha não é guardada nem devolvida."""
    _so_admin(user)
    if not _permitido("inicio", request):
        return _json({"erro": MUITAS_TENTATIVAS}, 429)
    chave = corpo.get("chave") if isinstance(corpo, dict) else None
    senha = corpo.get("senha") if isinstance(corpo, dict) else None
    if not isinstance(chave, str) or not chave.strip() or not isinstance(senha, str) or not senha:
        return _json({"erro": "Envie {chave: o conteúdo do arquivo chave-conteudo-privada.pem, senha}."}, 422)
    try:
        resultado = publicacao(db).instalar_chave_do_portal(chave.encode("utf-8"), senha, int(user.id), _ip(request),
                                                            _ua(request))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a recusa fica na auditoria (sem a senha)
        return _recusa(exc)
    finally:
        senha = corpo = None  # noqa: F841 - não guardar a senha além do pedido
    return _json(resultado, 201)


@router.post("/publicacao/versoes/{version_id}/assinar", dependencies=LIGADA)
def assinar(version_id: int, request: Request, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> JSONResponse:
    ensure_automation_action(db, user, _automacao_da_versao(db, version_id), "can_approve")
    if not _permitido("inicio", request):
        return _json({"erro": MUITAS_TENTATIVAS}, 429)
    settings = get_settings()
    try:
        destinos = []
        if "maquinas" in corpo and corpo["maquinas"] != []:
            ensure_permission(db, user, "maquinas.gerenciar")
            destinos = _destinos_confirmados(db, version_id, corpo)
        referencia = publicacao(db).iniciar(str(corpo.get("pedido") or ""), version_id, int(user.id), destinos=destinos)
        inicio = reautenticacao(db).iniciar(PUBLICAR, int(user.id), referencia, _ip(request), _ua(request))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.rollback()
        return _recusa(exc)
    except ProvedorIndisponivel:
        db.rollback()
        return _json({"erro": "Não foi possível falar com a Microsoft agora. Tente de novo.", "motivo": "provedor_indisponivel"}, 503)
    return _com_cookie(inicio.url, inicio.vinculo, settings)


def _destinos_confirmados(db: Session, version_id: int, corpo: dict[str, Any], *, travar: bool = False) -> list[str]:
    if corpo.get("revisado") is not True:
        raise PublicacaoRecusadaNoPortal("Confirme a revisão da versão e das máquinas selecionadas.")
    try:
        return preparos.conferir_destinos(db, corpo.get("maquinas"), version_id, travar=travar)
    except ValueError as exc:
        raise PublicacaoRecusadaNoPortal(str(exc)) from exc


def _gravar_envio(db: Session, version_id: int, user_id: int, destinos: list[str], python: str | None) -> set[str]:
    from modules.governance.infrastructure.adapters import build_governance_adapters

    antes = preparos.gravar_destinos(db, version_id, destinos, python)
    if antes != set(destinos):
        build_governance_adapters(db).audit.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="user", actor_id=str(user_id), action="maquina.preparo_alterado",
            resource_type="automation_version", resource_id=str(version_id),
            before={"maquinas": sorted(antes)}, after={"maquinas": destinos}))
    return antes | set(destinos)


def _avisar_destinos(db: Session, destinos: set[str]) -> None:
    """Após confirmar o envio. Se houver falha aqui, a reconciliação periódica lê os vínculos persistidos."""
    from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado

    if destinos:
        try:
            estado = montar_estado_desejado(db)
            for machine_id in sorted(destinos):
                estado.atualizar(machine_id)
            db.commit()
            avisar(estado.agents_avisar)
        except Exception:
            db.rollback()
            log.exception("preparo antecipado: erro ao avisar o Agent")


@router.get("/publicacao/versoes/{version_id}/destinos")
def destinos_da_versao(version_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    ensure_automation_action(db, user, _automacao_da_versao(db, version_id), "can_approve")
    ensure_permission(db, user, "maquinas.gerenciar")
    return _json(preparos.visao_dos_destinos(db, version_id))


@router.put("/publicacao/versoes/{version_id}/destinos")
def enviar_versao(version_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                 user: Any = Depends(get_current_user)) -> JSONResponse:
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

    automation_id = _automacao_da_versao(db, version_id)
    ensure_automation_action(db, user, automation_id, "can_approve")
    ensure_permission(db, user, "maquinas.gerenciar")
    db.get(CatalogAutomationVersionRecord, version_id, with_for_update=True)
    try:
        destinos = _destinos_confirmados(db, version_id, corpo, travar=True)
        python = publicacao(db).conferir_envio_assinado(version_id) if destinos else None
        afetadas = _gravar_envio(db, version_id, int(user.id), destinos, python)
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.rollback()
        return _recusa(exc)
    _avisar_destinos(db, afetadas)
    return _json(preparos.visao_dos_destinos(db, version_id))


# -- a volta da Microsoft ------------------------------------------------------------------------------
@router.get("/publicacao/microsoft/retorno", dependencies=LIGADA)
def retorno(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
    settings = get_settings()
    frontend = settings.frontend_url.rstrip("/")
    if not _permitido("retorno", request):
        return _redirecionar(f"{frontend}/automations", settings, apagar_cookie=False)
    afetadas: set[str] = set()
    try:
        volta = reautenticacao(db).retorno(dict(request.query_params), request.cookies.get(COOKIE), _ip(request), _ua(request))
        if volta.finalidade == DECLARAR:
            destino = _declarar(db, volta, request, frontend)
        else:
            destino = _assinar(db, volta, request, frontend, afetadas)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - a pessoa volta para a tela com um motivo, nunca vê um erro cru
        db.rollback()
        log.error("publicação: falha inesperada no retorno (%s)", type(exc).__name__)
        destino = f"{frontend}/automations"
    else:
        _avisar_destinos(db, afetadas)
    return _redirecionar(destino, settings)


def _assinar(db: Session, volta: Any, request: Request, frontend: str, afetadas: set[str]) -> str:
    caso = publicacao(db, com_cofre=volta.aceita)
    if not volta.aceita:
        resultado = caso.login_recusado(volta.referencia, volta.user_id, volta.motivo)
    else:
        pedido = caso.repo.pedido(volta.referencia) if volta.referencia else None
        automation_id = _automacao_do_pedido(db, pedido)
        pessoa = _pessoa(db, volta.user_id)
        if automation_id is not None and not _pode_publicar(db, pessoa, automation_id):
            resultado = caso.login_recusado(volta.referencia, volta.user_id, SEM_PERMISSAO)
        else:
            gravar = None
            try:
                if pedido and pedido.destinos:
                    ensure_permission(db, pessoa, "maquinas.gerenciar")
                    destinos = _destinos_confirmados(db, pedido.automation_version_id,
                                                     {"maquinas": pedido.destinos, "revisado": True}, travar=True)
                    gravar = lambda python: afetadas.update(
                        _gravar_envio(db, pedido.automation_version_id, volta.user_id, destinos, python))
            except HTTPException:
                resultado = caso.login_recusado(volta.referencia, volta.user_id, SEM_PERMISSAO)
            except PublicacaoRecusadaNoPortal:
                resultado = caso.login_recusado(volta.referencia, volta.user_id, "destino_indisponivel")
            else:
                # O access token do Key Vault só passa ao cofre, dentro desta requisição.
                resultado = caso.concluir(volta.referencia, volta.user_id, volta.token, volta.identidade.object_id,
                                          _ip(request), _ua(request), gravar_envio=gravar)
    if resultado.automation_id is None:
        return f"{frontend}/automations"
    situacao = "assinada" if resultado.assinada else "recusada"
    return (f"{frontend}/automations/{resultado.automation_id}#tecnico&"
            + _fragmento(assinatura=situacao, motivo=resultado.motivo, codigo=resultado.codigo, versao=resultado.version_id,
                         maquinas=len(afetadas) if resultado.assinada and afetadas else None))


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
