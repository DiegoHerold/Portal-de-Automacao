"""Publicar automação (09/12/2026): o rascunho que vai do GitHub ou da pasta local até a versão.

Do GitHub (10/12/2026): conexão, repositório, ramo (ou tag, ou commit), as automações daquele commit e um rascunho
para cada uma escolhida. Quase sempre o repositório é uma automação só, na raiz; pode ter várias, cada uma na pasta do
seu ``automation.yaml``.

- ``POST /publicacao/rascunhos/github/automacoes`` ``{conexao_id, dono, repositorio, referencia, tipo}`` → 200
  ``{commit, truncado, automacoes: [{caminho, chave, nome, versao, erro, automacao_existente: {id, nome, arquivada}}]}``:
  cada ``automation.yaml`` do commit (até 50; a raiz é ``caminho: ""``), sem baixar o repositório e sem gravar nada.
  ``truncado``: a lista pode estar incompleta (o GitHub cortou a árvore ou passou de 50).
- ``POST /publicacao/rascunhos/github`` ``{conexao_id, dono, repositorio, referencia, tipo: ramo|tag|commit, caminho?,
  commit?}`` → 201: baixa o commit exato (``commit``, quando vem, é usado no lugar de resolver a referência, para
  várias automações saírem do mesmo commit), extrai só a pasta ``caminho`` (``""`` = a raiz), monta o relatório e,
  sem erro, o pacote. Pasta inválida: 422.
- ``POST /publicacao/rascunhos/pasta`` ``{pasta, arquivos: [{caminho, tamanho, quantos?}], textos: {caminho: texto}}``
  → 201: o relatório pela lista; ``relatorio.incluidos.lista`` é o que o navegador compacta e envia.
- ``POST /publicacao/rascunhos/{id}/envio`` ``{tamanho, sha256}``: começa (ou retoma) o envio; ``envio.recebido`` diz
  de onde continuar.
- ``PUT /publicacao/rascunhos/{id}/envio?inicio=N`` (corpo: até 16 MB do ZIP) → ``{recebido}``; fora de ordem: 409
  ``{detail, recebido}``.
- ``POST /publicacao/rascunhos/{id}/envio/concluir``: confere e monta o relatório final.
- ``POST /publicacao/rascunhos/{id}/publicar`` ``{category_id?}`` → ``{automation_version_id, automation_id, ja_existia}``.
  Chave de uma automação apagada (``relatorio.automacao_existente.arquivada``, aviso ``AUTOMACAO_APAGADA``): publicar
  traz a automação de volta junto com a versão.
- ``GET /publicacao/rascunhos/{id}/arquivos`` → ``{arquivos: [{caminho, tamanho}]}``: a lista inteira do que entra
  (o relatório mostra no máximo 2.000); da pasta, é o que o navegador compacta.
- ``GET`` e ``DELETE /publicacao/rascunhos/{id}``.

Permissão: ``automacoes.gerenciar``. As respostas nunca trazem caminhos do servidor nem tokens.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.api.dependencies import get_current_user
from modules.access.application.use_cases import PermissionChecker
from modules.access.domain import AuthorizationDenied
from modules.access.infrastructure.adapters import build_access_adapters
from modules.catalog.application.dto import ActorDTO
from modules.catalog.domain.errors import CatalogValidationError, DuplicateAutomationVersionError
from modules.catalog.infrastructure.orm.models import GithubIntegrationRecord
from modules.catalog.infrastructure.rascunhos import PARTE_MAXIMA, EnvioForaDeOrdem, RascunhoInvalido, Rascunhos, descrever

router = APIRouter(prefix="/publicacao/rascunhos", tags=["publicacao"])


@router.post("/github", status_code=201)
def do_github(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
              user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _permitir(db, user)
    conexao, dono, repositorio, referencia, tipo = _origem_no_github(corpo)
    registro = _executar(db, lambda r: r.do_github(int(user.id), conexao, dono, repositorio, referencia, tipo,
                                                    caminho=corpo.get("caminho"), commit=corpo.get("commit")))
    return _resposta(db, registro)


@router.post("/github/automacoes")
def automacoes_do_github(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                         user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """As automações do commit (cada ``automation.yaml``): nada é baixado além da árvore e desses arquivos.
    ``atualizar: true`` pula a memória curta do GitHub (depois de um push)."""
    _permitir(db, user)
    conexao, dono, repositorio, referencia, tipo = _origem_no_github(corpo)
    atualizar = corpo.get("atualizar") is True
    return _executar(db, lambda r: r.automacoes_do_github(conexao, dono, repositorio, referencia, tipo,
                                                          atualizar=atualizar), gravar=False)


@router.post("/pasta", status_code=201)
def da_pasta(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _permitir(db, user)
    textos = corpo.get("textos") if isinstance(corpo.get("textos"), dict) else {}
    registro = _executar(db, lambda r: r.da_pasta(int(user.id), str(corpo.get("pasta") or ""), corpo.get("arquivos"),
                                                   textos))
    return _resposta(db, registro)


@router.get("/{rascunho_id}")
def ver(rascunho_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _permitir(db, user)
    return _resposta(db, _executar(db, lambda r: r.ver(rascunho_id), gravar=False))


@router.get("/{rascunho_id}/arquivos")
def arquivos_aprovados(rascunho_id: str, db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """A lista inteira do que entra (o relatório corta a dele): é o que o navegador compacta e envia."""
    _permitir(db, user)
    registro = _executar(db, lambda r: r.ver(rascunho_id), gravar=False)
    return {"arquivos": [{"caminho": a["caminho"], "tamanho": a["tamanho"]} for a in registro.arquivos or []]}


@router.post("/{rascunho_id}/envio")
def iniciar_envio(rascunho_id: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                  user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _permitir(db, user)
    tamanho = corpo.get("tamanho")
    registro = _executar(db, lambda r: r.iniciar_envio(rascunho_id, tamanho if isinstance(tamanho, int) else -1,
                                                        str(corpo.get("sha256") or "")))
    return _resposta(db, registro)


@router.put("/{rascunho_id}/envio")
async def receber_parte(rascunho_id: str, request: Request, inicio: int = Query(..., ge=0),
                        db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    await run_in_threadpool(_permitir, db, user)
    declarado = request.headers.get("content-length")
    if declarado is not None and declarado.isdigit() and int(declarado) > PARTE_MAXIMA:
        raise HTTPException(status_code=413, detail="Mande partes de até 16 MB.")
    corpo = bytearray()
    async for bloco in request.stream():
        corpo.extend(bloco)
        if len(corpo) > PARTE_MAXIMA:
            raise HTTPException(status_code=413, detail="Mande partes de até 16 MB.")
    try:
        registro = await run_in_threadpool(_executar, db, lambda r: r.receber_parte(rascunho_id, inicio, [bytes(corpo)]))
    except EnvioForaDeOrdem as exc:
        return JSONResponse(status_code=409, content={"detail": str(exc), "recebido": exc.recebido})
    return {"recebido": registro.envio_recebido, "tamanho": registro.envio_tamanho}


@router.post("/{rascunho_id}/envio/concluir")
def concluir_envio(rascunho_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _permitir(db, user)
    return _resposta(db, _executar(db, lambda r: r.concluir_envio(rascunho_id)))


@router.post("/{rascunho_id}/publicar")
def publicar(rascunho_id: str, corpo: dict[str, Any] | None = Body(default=None), db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _permitir(db, user)
    categoria = (corpo or {}).get("category_id")
    ator = ActorDTO(actor_type="user", actor_id=str(user.id), actor_email=user.email)
    try:
        resultado = Rascunhos(db).publicar(rascunho_id, ator, int(categoria) if categoria is not None else None)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RascunhoInvalido as exc:
        db.commit()  # um rascunho vencido fica marcado
        raise _recusa(exc) from exc
    except DuplicateAutomationVersionError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Esta versão já existe: aumente o version no automation.yaml.") from exc
    except CatalogValidationError as exc:
        db.rollback()
        mensagem = "Escolha a categoria da automação nova." if "category_id" in str(exc) else str(exc)
        raise HTTPException(status_code=422, detail=mensagem) from exc
    db.commit()
    return resultado


@router.delete("/{rascunho_id}", status_code=204, response_class=Response)
def descartar(rascunho_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Response:
    _permitir(db, user)
    _executar(db, lambda r: r.descartar(rascunho_id))
    return Response(status_code=204)


def _executar(db: Session, acao: Any, gravar: bool = True) -> Any:
    try:
        resultado = acao(Rascunhos(db))
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except EnvioForaDeOrdem:
        db.commit()
        raise
    except RascunhoInvalido as exc:
        db.commit() if exc.status in (409, 410) else db.rollback()
        raise _recusa(exc) from exc
    if gravar:
        db.commit()
    return resultado


def _origem_no_github(corpo: dict[str, Any]) -> tuple[int, str, str, str, str]:
    try:
        conexao = int(corpo.get("conexao_id"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Escolha a conexão do GitHub.") from exc
    return (conexao, str(corpo.get("dono") or ""), str(corpo.get("repositorio") or ""),
            str(corpo.get("referencia") or ""), str(corpo.get("tipo") or ""))


def _resposta(db: Session, registro: Any) -> dict[str, Any]:
    integracao = db.get(GithubIntegrationRecord, registro.integration_id) if registro.integration_id else None
    return descrever(registro, integracao)


def _permitir(db: Session, user: Any) -> None:
    try:
        PermissionChecker(build_access_adapters(db).access).ensure_permission(user, "automacoes.gerenciar")
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _recusa(exc: RascunhoInvalido) -> HTTPException:
    """Com o código da recusa do GitHub (``GITHUB_<TIPO>``), a tela mostra o estado certo; sem ele, só a frase."""
    if exc.codigo:
        return http_error(exc.status, exc.codigo, str(exc))
    return HTTPException(status_code=exc.status, detail=str(exc))
