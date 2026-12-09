"""Catálogo de componentes (Fase 3, 09/12/2026). Ver: ``runtimes.ver``; mudar: ``runtimes.gerenciar`` (admin pode tudo).

- ``GET /componentes`` → ``[Componente]`` (com ``usado_por``: versões publicadas que pedem).
- ``POST /componentes`` (201) · ``PUT /componentes/{chave}`` · ``DELETE /componentes/{chave}`` (204; 409 se alguma
  versão publicada pede o componente: desative com ``ativo: false``).

Regras: ``tipo`` em programa | executavel | servico | odbc | runtime; ``padrao`` até 200; a expressão de programa e
odbc compila no Python e não tem ``(?``, ``\\1``..``\\9``, ``\\k`` nem lookaround (422 com a mensagem).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Response, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.catalog.application.componentes import (
    CatalogoDeComponentes,
    ComponenteEmUso,
    ComponenteJaExiste,
    ComponenteNaoEncontrado,
)
from modules.catalog.domain.componentes import ComponenteInvalido
from modules.catalog.infrastructure.repositories.sqlalchemy_componentes import SqlAlchemyComponentes

router = APIRouter(tags=["catalog"])

VER = [Depends(precisa("runtimes.ver", "runtimes.gerenciar"))]
MUDAR = [Depends(precisa("runtimes.gerenciar"))]


def _catalogo(db: Session) -> CatalogoDeComponentes:
    return CatalogoDeComponentes(SqlAlchemyComponentes(db), db)


def _executar(db: Session, acao: Any) -> Any:
    try:
        return acao()
    except ComponenteInvalido as exc:
        db.rollback()
        raise http_error(status.HTTP_422_UNPROCESSABLE_ENTITY, "VALIDATION_ERROR", str(exc)) from exc
    except ComponenteNaoEncontrado as exc:
        db.rollback()
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", str(exc)) from exc
    except (ComponenteJaExiste, ComponenteEmUso) as exc:
        db.rollback()
        raise http_error(status.HTTP_409_CONFLICT, "CONFLICT", str(exc)) from exc


@router.get("/componentes", dependencies=VER)
def listar(db: Session = Depends(get_db)) -> Any:
    return jsonable_encoder(_catalogo(db).listar())


@router.post("/componentes", status_code=201, dependencies=MUDAR)
def criar(corpo: Any = Body(...), db: Session = Depends(get_db)) -> Any:
    return jsonable_encoder(_executar(db, lambda: _catalogo(db).criar(corpo)))


@router.put("/componentes/{chave}", dependencies=MUDAR)
def alterar(chave: str, corpo: Any = Body(...), db: Session = Depends(get_db)) -> Any:
    return jsonable_encoder(_executar(db, lambda: _catalogo(db).alterar(chave, corpo)))


@router.delete("/componentes/{chave}", status_code=204, dependencies=MUDAR)
def apagar(chave: str, db: Session = Depends(get_db)) -> Response:
    _executar(db, lambda: _catalogo(db).apagar(chave))
    return Response(status_code=204)
