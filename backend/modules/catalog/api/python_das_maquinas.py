"""Área Runtimes › Python das máquinas (Agent 0.5.0, ADR-068): o ciclo de vida do Python que o Portal Biason instala.

- ``GET /runtimes/python-das-maquinas`` (``runtimes.ver``) → ``{assinar_no_portal, versoes: [...], problemas: [...]}``:
  cada versão da pasta dos runtimes com a situação (``pronto``, ``aguardando_assinatura``, ``descontinuado``,
  ``recusado`` com o código e ``erro_explicado``), tamanho, SHA-256, chave e data da assinatura, o preparo, as
  automações e as máquinas que usam (com a situação da implantação: ``disponivel`` é o runtime validado na máquina).
  ``problemas``: Python pedido por versões distribuídas sem versão pronta, e implantações que falharam no runtime.
- ``POST /runtimes/python-das-maquinas/preparar`` (``runtimes.gerenciar``, multipart ``arquivo`` + ``versao``) → ``201``
  com a versão ``aguardando_assinatura``. Recusas ``{erro, codigo?}``: ``409`` já assinada ou já preparada, ``413``
  grande demais, ``422`` arquivo ou versão que não confere.
- ``POST /runtimes/python-das-maquinas/{versao}/assinar`` ``{senha}`` (``runtimes.gerenciar``) → a versão ``pronto``.
  Mesmas recusas da assinatura no Portal (``404 SEM_CHAVE_NO_PORTAL``, ``409 CHAVE_DESCONHECIDA``, ``422
  SENHA_INCORRETA``, ``429 MUITAS_TENTATIVAS``) e as do preparo (``404 SEM_PREPARO``, ``409 HASH_DIFERENTE``...).
- ``DELETE /runtimes/python-das-maquinas/{versao}/preparo`` (``runtimes.gerenciar``) → ``204``; assinada: ``409``.
- ``POST /runtimes/python-das-maquinas/{versao}/descontinuar`` ``{motivo?}`` e ``.../reativar`` (``runtimes.gerenciar``).

Síncronas de propósito: abrir a chave (PBKDF2) e montar o ZIP não podem travar o laço de eventos.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, Form, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.access.api.dependencies import get_current_user
from modules.catalog.application.publicacao import PublicacaoRecusadaNoPortal
from modules.catalog.application.runtimes import CHAVE_DO_PYTHON, RuntimeRecusado, VersaoDoRuntime
from modules.catalog.infrastructure.publicacao import montar_publicacao, montar_runtimes
from modules.catalog.infrastructure.runtimes_em_uso import usos_do_python
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.adapters import build_governance_adapters
from modules.shared.infrastructure.catalogo_de_erros import explicar

router = APIRouter(tags=["catalog"])

VER = [Depends(precisa("runtimes.ver", "runtimes.gerenciar"))]
MUDAR = [Depends(precisa("runtimes.gerenciar"))]
SEM_CACHE = {"Cache-Control": "no-store"}
FALHAS_DO_RUNTIME = {"RUNTIME_UNAVAILABLE", "RUNTIME_PREPARATION_FAILED", "RUNTIME_INVALID", "ENVIRONMENT_CREATION_FAILED"}


def _json(conteudo: Any, status_code: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=jsonable_encoder(conteudo), headers=SEM_CACHE)


def _erro(mensagem: str, status_code: int, codigo: str | None = None) -> JSONResponse:
    return _json({"erro": mensagem, **({"codigo": codigo} if codigo else {})}, status_code)


def _quem(user: Any) -> str:
    return str(getattr(user, "email", None) or getattr(user, "id", ""))


def _versao(v: VersaoDoRuntime, usos: dict[str, Any] | None = None) -> dict[str, Any]:
    uso = (usos or {}).get(v.versao) if v.chave == CHAVE_DO_PYTHON else None
    return {
        "chave": v.chave, "versao": v.versao, "situacao": v.situacao, "recusa": v.recusa, "detalhe": v.detalhe,
        "erro_explicado": explicar(v.recusa) if v.recusa else None,
        "tamanho": v.tamanho, "sha256": v.sha256, "arquivos": v.arquivos, "key_id": v.key_id, "assinado_em": v.assinado_em,
        "preparo": v.preparo, "descontinuado": v.descontinuado,
        "automacoes": (uso or {}).get("automacoes", []), "maquinas": (uso or {}).get("maquinas", []),
    }


def _auditar(db: Session, user: Any, request: Request, acao: str, versao: str, dados: dict[str, Any] | None = None) -> None:
    build_governance_adapters(db).audit.append(AuditEvent(
        id=f"aud_{uuid4().hex}", actor_type="user", actor_id=str(user.id), action=acao, resource_type="runtime",
        resource_id=f"{CHAVE_DO_PYTHON}/{versao}", metadata=dados or {},
        ip=request.client.host if request.client else None, user_agent=request.headers.get("user-agent")))


@router.get("/runtimes/python-das-maquinas", dependencies=VER)
def listar(db: Session = Depends(get_db)) -> JSONResponse:
    runtimes = montar_runtimes(db)
    usos = usos_do_python(db)
    versoes = runtimes.listar()
    prontas = {v.versao for v in versoes if v.chave == CHAVE_DO_PYTHON and v.situacao == "pronto"}
    problemas: list[dict[str, Any]] = []
    for python, uso in sorted(usos.items()):
        if python not in prontas:
            existente = next((v for v in versoes if v.chave == CHAVE_DO_PYTHON and v.versao == python), None)
            motivo = ("não existe na área Runtimes" if existente is None
                      else {"aguardando_assinatura": "está preparado mas ainda não foi assinado",
                            "descontinuado": "foi descontinuado"}.get(existente.situacao, f"foi recusado ({existente.recusa})"))
            problemas.append({"codigo": "RUNTIME_UNAVAILABLE", "python": python,
                              "mensagem": f"O Python {python} {motivo}, mas {len(uso['automacoes'])} versão(ões) de automação "
                                          f"distribuída(s) precisa(m) dele.",
                              "erro_explicado": explicar("RUNTIME_UNAVAILABLE"), "automacoes": uso["automacoes"],
                              "maquinas": [m["nome"] for m in uso["maquinas"]]})
        for maquina in uso["maquinas"]:
            if maquina["codigo"] in FALHAS_DO_RUNTIME:
                problemas.append({"codigo": maquina["codigo"], "python": python,
                                  "mensagem": f"Na máquina {maquina['nome']}, a implantação de {maquina['automacao']} "
                                              f"v{maquina['versao']} falhou no Python {python}.",
                                  "erro_explicado": explicar(maquina["codigo"]), "automacoes": [], "maquinas": [maquina["nome"]]})
    try:
        assinar_no_portal = montar_publicacao(db).pronta_no_portal()
    except Exception:  # noqa: BLE001 - a lista não depende da chave
        assinar_no_portal = False
    return _json({"pasta": str(runtimes.pasta), "assinar_no_portal": assinar_no_portal,
                  "versoes": [_versao(v, usos) for v in versoes], "problemas": problemas})


@router.post("/runtimes/python-das-maquinas/preparar", status_code=201, dependencies=MUDAR)
def preparar(request: Request, arquivo: UploadFile = File(...), versao: str = Form(...), db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> JSONResponse:
    try:
        resultado = montar_runtimes(db).preparar_python(arquivo.file, arquivo.filename or "", versao.strip(), _quem(user))
    except RuntimeRecusado as exc:
        return _erro(str(exc), exc.status, exc.codigo)
    _auditar(db, user, request, "runtime.preparado", resultado.versao, {"origem": resultado.preparo.get("origem") if resultado.preparo else None,
                                                                         "sha256": resultado.sha256})
    db.commit()
    return _json(_versao(resultado), 201)


@router.post("/runtimes/python-das-maquinas/{versao}/assinar", dependencies=MUDAR)
def assinar(versao: str, request: Request, corpo: Any = Body(None), db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> JSONResponse:
    senha = corpo.get("senha") if isinstance(corpo, dict) else None
    if not isinstance(senha, str) or not senha:
        return _erro("Envie {senha}.", 422)
    runtimes = montar_runtimes(db)
    try:
        resultado = montar_publicacao(db).assinar_runtime_no_portal(
            lambda: runtimes.manifesto_para_assinar(CHAVE_DO_PYTHON, versao),
            lambda envelope: runtimes.gravar_assinado(CHAVE_DO_PYTHON, versao, envelope),
            {"runtime": f"{CHAVE_DO_PYTHON}/{versao}"}, senha, int(user.id),
            request.client.host if request.client else None, request.headers.get("user-agent"))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a senha recusada fica na auditoria (sem o valor)
        return _erro(exc.mensagem, exc.status, exc.codigo)
    except RuntimeRecusado as exc:
        db.commit()
        return _erro(str(exc), exc.status, exc.codigo)
    finally:
        senha = corpo = None  # noqa: F841 - não guardar a senha além do pedido
    return _json(_versao(resultado))


@router.delete("/runtimes/python-das-maquinas/{versao}/preparo", status_code=204, dependencies=MUDAR)
def descartar(versao: str, request: Request, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Response:
    try:
        montar_runtimes(db).descartar_preparo(CHAVE_DO_PYTHON, versao)
    except RuntimeRecusado as exc:
        return _erro(str(exc), exc.status, exc.codigo)
    _auditar(db, user, request, "runtime.preparo_descartado", versao)
    db.commit()
    return Response(status_code=204)


@router.post("/runtimes/python-das-maquinas/{versao}/descontinuar", dependencies=MUDAR)
def descontinuar(versao: str, request: Request, corpo: Any = Body(None), db: Session = Depends(get_db),
                 user: Any = Depends(get_current_user)) -> JSONResponse:
    motivo = corpo.get("motivo") if isinstance(corpo, dict) else None
    if motivo is not None and not isinstance(motivo, str):
        return _erro("Envie {motivo?: texto}.", 422)
    try:
        resultado = montar_runtimes(db).descontinuar(CHAVE_DO_PYTHON, versao, _quem(user), motivo)
    except RuntimeRecusado as exc:
        return _erro(str(exc), exc.status, exc.codigo)
    _auditar(db, user, request, "runtime.descontinuado", versao, {"motivo": (resultado.descontinuado or {}).get("motivo")})
    db.commit()
    return _json(_versao(resultado, usos_do_python(db)))


@router.post("/runtimes/python-das-maquinas/{versao}/reativar", dependencies=MUDAR)
def reativar(versao: str, request: Request, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> JSONResponse:
    try:
        resultado = montar_runtimes(db).reativar(CHAVE_DO_PYTHON, versao)
    except RuntimeRecusado as exc:
        return _erro(str(exc), exc.status, exc.codigo)
    _auditar(db, user, request, "runtime.reativado", versao)
    db.commit()
    return _json(_versao(resultado, usos_do_python(db)))
