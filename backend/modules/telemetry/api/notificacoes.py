"""Notificações (ADR-095): os avisos de cada pessoa e o que ela escolhe receber.

- ``GET /notificacoes?limite=&so_nao_lidas=&antes=``: os avisos do sininho, do mais novo, quantos estão por ler e o
  cursor para carregar mais.
- ``POST /notificacoes/lidas`` ``{ids?}`` e ``POST /notificacoes/nao-lidas`` ``{ids}``: muda só o estado de leitura
  (a pendência, a execução e a distribuição não mudam).
- ``GET /notificacoes/avisos``: SSE que avisa "mudou" quando chega aviso para a pessoa ou ela lê um (outra aba,
  outro aparelho).
- ``GET`` e ``PUT /notificacoes/preferencias``: a escolha de cada evento (abrangência e canais) e o e-mail de destino.
  ``POST /notificacoes/preferencias/padrao``: volta ao padrão do perfil.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.config import get_settings
from infrastructure.database import get_db, get_session_factory
from modules.access.api.dependencies import get_current_user
from modules.telemetry.domain.notificacoes import (
    ABRANGENCIAS,
    DE_EXECUCAO,
    DE_INFRAESTRUTURA,
    DISTRIBUICAO,
    PreferenciaInvalida,
    disponiveis,
    endereco_valido,
    escolhas_de,
    validar_escolhas,
)
from modules.telemetry.infrastructure.email_graph import situacao_do_envio
from modules.telemetry.infrastructure.repositories.sqlalchemy_notificacoes import GESTORES

router = APIRouter(tags=["notificacoes"])

EVENTOS_NA_TELA = {
    "intervencao": ("Intervenção humana necessária",
                    "Quando uma execução ou um item depende de uma pessoa para continuar: CAPTCHA, informação que "
                    "falta, documento não encontrado, validação manual."),
    "concluida": ("Execução concluída", "Quando uma execução termina com sucesso e o resultado está disponível."),
    "falha": ("Execução com falha", "Quando uma execução termina com erro ou com itens que falharam. Um aviso por "
                                     "execução, com o resumo."),
    "distribuicao": ("Resultado de distribuição", "Quando uma distribuição de versão termina: todas atualizadas, "
                                                   "parte delas, ou com falha. Um aviso por distribuição."),
    "maquina_indisponivel": ("Máquina ou Agent indisponível", "Quando uma máquina que deveria estar disponível para "
                                                              "de responder. Um aviso por queda."),
    "fila_sem_processamento": ("Fila sem processamento", "Quando há execuções esperando há mais de 15 min sem "
                                                         "condição de começar. Fila só ocupada não conta."),
}
ROTULOS_DA_ABRANGENCIA = {
    "nenhuma": "Não receber", "minhas": "Minhas execuções e agendamentos", "selecionadas": "Automações selecionadas",
    "todas": "Todas as automações às quais tenho acesso", "receber": "Receber alertas de infraestrutura",
}
ROTULOS_ESPECIAIS = {
    ("intervencao", "minhas"): "Minhas execuções e pendências atribuídas a mim",
    ("distribuicao", "minhas"): "Distribuições iniciadas por mim",
    ("distribuicao", "todas"): "Todas as distribuições às quais tenho acesso",
}


def _gestor(user: Any) -> bool:
    return getattr(getattr(user, "role", None), "slug", None) in GESTORES


def _repo(db: Session) -> Any:
    from modules.telemetry.infrastructure.adapters.notificacoes import notificacoes

    return notificacoes(db)


def _distribui(db: Session, user: Any) -> bool:
    from modules.telemetry.infrastructure.adapters.notificacoes import quem_distribui

    return bool(quem_distribui(db)(user))


def _avisar(user_id: int) -> None:
    from modules.telemetry.infrastructure.adapters.notificacoes import avisar_sininho

    avisar_sininho([user_id])


class Marcar(BaseModel):
    ids: list[str] | None = Field(default=None, max_length=500)


@router.get("/notificacoes")
def listar(limite: int = Query(default=20, ge=1, le=100), so_nao_lidas: bool = Query(default=False),
           antes: str | None = Query(default=None, max_length=80), db: Session = Depends(get_db),
           user: Any = Depends(get_current_user)) -> dict[str, Any]:
    avisos, nao_lidas, cursor = _repo(db).do_usuario(int(user.id), limite, so_nao_lidas=so_nao_lidas, antes=antes)
    return {"avisos": avisos, "nao_lidas": nao_lidas, "cursor": cursor}


@router.post("/notificacoes/lidas")
def marcar_lidas(corpo: Marcar, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, int]:
    repo = _repo(db)
    n = repo.marcar(int(user.id), corpo.ids, True, datetime.now(UTC))
    db.commit()
    _avisar(int(user.id))
    return {"marcadas": n, "nao_lidas": repo.nao_lidas(int(user.id))}


@router.post("/notificacoes/nao-lidas")
def marcar_nao_lidas(corpo: Marcar, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, int]:
    if not corpo.ids:
        raise http_error(status.HTTP_422_UNPROCESSABLE_ENTITY, "VALIDATION_ERROR", "Indique os avisos.")
    repo = _repo(db)
    n = repo.marcar(int(user.id), corpo.ids, False, datetime.now(UTC))
    db.commit()
    _avisar(int(user.id))
    return {"marcadas": n, "nao_lidas": repo.nao_lidas(int(user.id))}


@router.get("/notificacoes/avisos")
def avisos(request: Request, fabrica: Any = Depends(get_session_factory)) -> Response:
    """SSE: "mudou" quando chega aviso para a pessoa ou ela lê/desmarca um. Token só no cabeçalho."""
    from modules.telemetry.api.acompanhar import fluxo_de_avisos, usuario_do_cabecalho
    from modules.telemetry.infrastructure.realtime.postgres import CANAL_SININHO

    with fabrica() as db:
        user = usuario_do_cabecalho(db, request)
    return fluxo_de_avisos(request, CANAL_SININHO, str(user.id))


def _automacoes_visiveis(db: Session, user: Any) -> list[dict[str, Any]]:
    """As automações que a pessoa pode ver (para "Automações selecionadas")."""
    from modules.access.api.authorization import acesso_por_automacao
    from modules.access.application.use_cases import PermissionChecker
    from modules.access.domain.concessao import CENTRAL_DE_TELAS, VER_EXECUCOES
    from modules.access.infrastructure.adapters import build_access_adapters
    from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord

    acesso = acesso_por_automacao(db)
    todas = PermissionChecker(build_access_adapters(db).access).has_permission(user, CENTRAL_DE_TELAS)
    linhas = db.execute(select(CatalogAutomationRecord.id, CatalogAutomationRecord.name)
                        .order_by(CatalogAutomationRecord.name)).all()
    return [{"id": i, "nome": n} for i, n in linhas if todas or acesso.pode(user, i, VER_EXECUCOES)]


def _preferencia(db: Session, user: Any) -> dict[str, Any]:
    guardadas, email_destino = _repo(db).preferencia(int(user.id))
    gestor, distribui = _gestor(user), _distribui(db, user)
    escolhas = escolhas_de(guardadas, gestor, distribui)
    grupos = [("execucoes", "Execuções", list(DE_EXECUCAO)),
              ("administracao", "Administração e infraestrutura",
               [e for e in (DISTRIBUICAO, *DE_INFRAESTRUTURA) if e in disponiveis(gestor, distribui)])]
    return {
        "grupos": [{"id": gid, "titulo": titulo, "eventos": [{
            "evento": e, "nome": EVENTOS_NA_TELA[e][0], "descricao": EVENTOS_NA_TELA[e][1],
            "abrangencias": [{"valor": a, "rotulo": ROTULOS_ESPECIAIS.get((e, a), ROTULOS_DA_ABRANGENCIA[a])}
                             for a in ABRANGENCIAS[e]],
            "escolha": escolhas[e].como_dict(),
            "configurada": isinstance((guardadas or {}).get(e), dict),
        } for e in eventos]} for gid, titulo, eventos in grupos if eventos],
        "automacoes": _automacoes_visiveis(db, user),
        "email_da_conta": getattr(user, "email", None),
        "email_destino": email_destino,
        "envio_por_email": situacao_do_envio(get_settings()),
    }


@router.get("/notificacoes/preferencias")
def ver_preferencia(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    return _preferencia(db, user)


@router.put("/notificacoes/preferencias")
def gravar_preferencia(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> dict[str, Any]:
    gestor, distribui = _gestor(user), _distribui(db, user)
    visiveis = {a["id"] for a in _automacoes_visiveis(db, user)}
    destino = (corpo.get("email_destino") or "").strip() or None
    try:
        eventos = validar_escolhas(corpo.get("eventos"), gestor, distribui, lambda a: a in visiveis)
        if destino is not None and endereco_valido(destino) is None:
            raise PreferenciaInvalida("o e-mail de destino não é um endereço válido")
    except PreferenciaInvalida as exc:
        raise http_error(status.HTTP_422_UNPROCESSABLE_ENTITY, "VALIDATION_ERROR", str(exc)) from exc
    repo = _repo(db)
    guardadas, _ = repo.preferencia(int(user.id))
    # Evento que a tela não mandou (outro perfil, tela antiga) continua como estava.
    repo.gravar_preferencia(int(user.id), {**(guardadas or {}), **eventos}, endereco_valido(destino) if destino else None)
    db.commit()
    return _preferencia(db, user)


@router.post("/notificacoes/preferencias/padrao")
def restaurar_padrao(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _repo(db).restaurar_padrao(int(user.id))
    db.commit()
    return _preferencia(db, user)

