"""Distribuição de uma versão assinada para várias máquinas (Fase 3, 09/12/2026).

Quem pode: aprovar a automação da versão (``can_approve``) e gerenciar máquinas (``maquinas.gerenciar``).

- ``GET /distribuicoes/previa?versao_id=N``: cada máquina autorizada com a classe e os motivos.
- ``POST /distribuicoes`` ``{versao_id, maquinas, confirmado: true}`` → 201 com o detalhe.
- ``GET /distribuicoes?versao_id=&automation_id=``: as 50 mais novas.
- ``GET /distribuicoes/{id}``: o detalhe, máquina a máquina.
- ``POST /distribuicoes/{id}/maquinas/{maquina_id}/tentar-de-novo``: falhou, não atende ou bloqueada → na fila.
- ``POST /distribuicoes/{id}/cancelar``: quem está na fila sai; quem já está preparando segue até o fim.
- ``GET /distribuicoes/{id}/maquinas/{maquina_id}/implantacao`` (Fase 4): o último relatório da implantação da versão
  da distribuição na máquina, ``{situacao, revisao, iniciada_em, atualizada_em, recebido_em, etapas, testes,
  configuracao_faltando}``; 404 enquanto a máquina não mandou.

ADR-095, a distribuição aberta (a aba temporária da automação):
- ``GET /distribuicoes/abertas``: a aberta de cada automação que a pessoa distribui (em configuração, distribuindo
  ou com pendências), para o indicador do Catálogo. Sem "Máquinas › Gerenciar": lista vazia.
- ``GET /automations/{id}/distribuicao-aberta``: a aberta desta automação, com o rascunho ou o detalhe.
- ``PUT /automations/{id}/distribuicao-aberta/rascunho`` ``{versao_id, maquinas, filtros, etapa}``: guarda a
  configuração (a cada mudança). ``DELETE`` descarta.
- ``POST /distribuicoes/{id}/encerrar``: fecha a com pendências. ``POST /distribuicoes/{id}/tentar-de-novo``: põe
  de novo na fila só as máquinas que falharam.

Agent 0.5.0: cada máquina com ``erro_codigo`` e cada etapa com ``error_code`` trazem ``erro_explicado`` ``{codigo,
titulo, o_que_fazer, quem_resolve, tenta_de_novo}``, do catálogo único (``contracts/errors/v1/catalogo.json``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.api.authorization import ensure_automation_action, ensure_permission
from modules.access.api.dependencies import get_current_user
from modules.fleet.application.distribuicoes import DistribuicaoRecusada
from modules.fleet.infrastructure import distribuicao_aberta as aberta
from modules.fleet.infrastructure.distribuicoes import admitir_na_fila, montar_distribuicoes
from modules.fleet.infrastructure.implantacoes import montar_implantacoes
from modules.fleet.infrastructure.versoes_do_agent import avisar
from modules.shared.infrastructure.catalogo_de_erros import explicar

router = APIRouter(tags=["fleet"])


def _explicado(detalhe: dict[str, Any]) -> dict[str, Any]:
    """O detalhe da distribuição com o que fazer em cada máquina que falhou (do catálogo de erros)."""
    for maquina in detalhe.get("maquinas") or []:
        maquina["erro_explicado"] = explicar(maquina.get("erro_codigo"))
    return detalhe


def _recusa(exc: DistribuicaoRecusada) -> HTTPException:
    return http_error(exc.status, exc.codigo, exc.mensagem, exc.detalhes)


def _recusa_aberta(exc: aberta.DistribuicaoAbertaRecusada) -> HTTPException:
    return http_error(exc.status, exc.codigo, exc.mensagem, exc.detalhes)


def _conferir_acesso(db: Session, user: Any, automation_id: int) -> None:
    ensure_automation_action(db, user, automation_id, "can_approve")
    ensure_permission(db, user, "maquinas.gerenciar")


def _automacao_da_versao(db: Session, version_id: int) -> int:
    versao = montar_distribuicoes(db).repo.versao(version_id)
    if versao is None:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Versão não encontrada.")
    return versao.automation_id


def _distribuicao_permitida(db: Session, user: Any, dist_id: str) -> Any:
    servico = montar_distribuicoes(db)
    try:
        dist = servico.distribuicao(dist_id)
    except DistribuicaoRecusada as exc:
        raise _recusa(exc) from exc
    _conferir_acesso(db, user, dist.automation_id)
    return servico


@router.get("/distribuicoes/previa")
def previa(versao_id: int = Query(..., ge=1), db: Session = Depends(get_db),
           user: Any = Depends(get_current_user)) -> Any:
    _conferir_acesso(db, user, _automacao_da_versao(db, versao_id))
    try:
        return montar_distribuicoes(db).previa(versao_id)
    except DistribuicaoRecusada as exc:
        raise _recusa(exc) from exc


@router.post("/distribuicoes", status_code=status.HTTP_201_CREATED)
def criar(corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
          user: Any = Depends(get_current_user)) -> Any:
    versao_id = corpo.get("versao_id")
    if not isinstance(versao_id, int) or isinstance(versao_id, bool) or versao_id < 1:
        raise http_error(status.HTTP_422_UNPROCESSABLE_ENTITY, "VALIDATION_ERROR", "Informe a versão (versao_id).")
    automation_id = _automacao_da_versao(db, versao_id)
    _conferir_acesso(db, user, automation_id)
    servico = montar_distribuicoes(db)
    try:
        aberta.conferir_antes_de_criar(db, automation_id)
        dist_id = servico.criar(versao_id, corpo, int(user.id))
        aberta.depois_de_criar(db, automation_id, dist_id, int(user.id))
        db.commit()
    except aberta.DistribuicaoAbertaRecusada as exc:
        db.rollback()
        raise _recusa_aberta(exc) from exc
    except DistribuicaoRecusada as exc:
        db.rollback()
        raise _recusa(exc) from exc
    except Exception:
        db.rollback()
        raise
    avisar(servico.agents_avisar)
    admitir_na_fila(db)
    return _explicado(montar_distribuicoes(db).detalhe(dist_id))


@router.get("/distribuicoes")
def listar(versao_id: int | None = Query(None, ge=1), automation_id: int | None = Query(None, ge=1),
           db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    ensure_permission(db, user, "maquinas.gerenciar")
    if versao_id is not None:
        _conferir_acesso(db, user, _automacao_da_versao(db, versao_id))
    if automation_id is not None:
        _conferir_acesso(db, user, automation_id)
    vistas: dict[int, bool] = {}

    def pode_ver(automacao: int) -> bool:
        if automacao not in vistas:
            try:
                ensure_automation_action(db, user, automacao, "can_approve")
                vistas[automacao] = True
            except HTTPException:
                vistas[automacao] = False
        return vistas[automacao]

    return montar_distribuicoes(db).listar(version_id=versao_id, automation_id=automation_id, pode_ver=pode_ver)


@router.get("/distribuicoes/abertas")
def abertas(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    try:
        ensure_permission(db, user, "maquinas.gerenciar")
    except HTTPException:
        return []
    saida = []
    for automation_id, resumo in aberta.abertas(db).items():
        try:
            ensure_automation_action(db, user, automation_id, "can_approve")
        except HTTPException:
            continue
        saida.append({"automation_id": automation_id, **{k: v for k, v in resumo.items() if k != "por"}})
    return saida


@router.get("/automations/{automation_id}/distribuicao-aberta")
def da_automacao(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    """A distribuição aberta desta automação: ``{aberta: null}`` sem nenhuma (ou para quem não distribui)."""
    try:
        _conferir_acesso(db, user, automation_id)
    except HTTPException:
        return {"aberta": None}
    resumo = aberta.abertas(db, [automation_id]).get(automation_id)
    if resumo is None:
        return {"aberta": None}
    saida: dict[str, Any] = {"aberta": {k: v for k, v in resumo.items() if k != "por"}}
    if resumo["tipo"] == aberta.CONFIGURACAO:
        saida["rascunho"] = aberta.rascunho(db, automation_id)
    else:
        saida["distribuicao"] = _explicado(montar_distribuicoes(db).detalhe(resumo["distribuicao_id"]))
    return saida


@router.put("/automations/{automation_id}/distribuicao-aberta/rascunho")
def guardar_rascunho(automation_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                     user: Any = Depends(get_current_user)) -> Any:
    _conferir_acesso(db, user, automation_id)
    versao_id = corpo.get("versao_id")
    if isinstance(versao_id, int) and not isinstance(versao_id, bool) and _automacao_da_versao(db, versao_id) != automation_id:
        raise http_error(status.HTTP_422_UNPROCESSABLE_ENTITY, "VALIDATION_ERROR", "A versão é de outra automação.")
    try:
        guardado = aberta.guardar_rascunho(db, automation_id, corpo, int(user.id))
        db.commit()
    except aberta.DistribuicaoAbertaRecusada as exc:
        db.rollback()
        raise _recusa_aberta(exc) from exc
    return guardado


@router.delete("/automations/{automation_id}/distribuicao-aberta/rascunho")
def descartar_rascunho(automation_id: int, db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> dict[str, bool]:
    _conferir_acesso(db, user, automation_id)
    descartado = aberta.descartar_rascunho(db, automation_id)
    db.commit()
    return {"descartado": descartado}


@router.post("/distribuicoes/{dist_id}/encerrar")
def encerrar(dist_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    _distribuicao_permitida(db, user, dist_id)
    try:
        aberta.encerrar(db, dist_id, int(user.id))
        db.commit()
    except aberta.DistribuicaoAbertaRecusada as exc:
        db.rollback()
        raise _recusa_aberta(exc) from exc
    return _explicado(montar_distribuicoes(db).detalhe(dist_id))


@router.post("/distribuicoes/{dist_id}/tentar-de-novo")
def tentar_de_novo_as_que_falharam(dist_id: str, db: Session = Depends(get_db),
                                   user: Any = Depends(get_current_user)) -> Any:
    """Só as máquinas que falharam, não atendem ou foram bloqueadas voltam à fila; as prontas não recebem de novo."""
    servico = _distribuicao_permitida(db, user, dist_id)
    recusadas: dict[str, str] = {}
    for machine_id in aberta.maquinas_para_tentar_de_novo(db, dist_id):
        try:
            servico.tentar_de_novo(dist_id, machine_id, int(user.id))
            db.commit()
        except DistribuicaoRecusada as exc:
            db.rollback()
            recusadas[machine_id] = exc.mensagem
    admitir_na_fila(db)
    return {**_explicado(montar_distribuicoes(db).detalhe(dist_id)), "recusadas": recusadas}


@router.get("/distribuicoes/{dist_id}")
def detalhe(dist_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    return _explicado(_distribuicao_permitida(db, user, dist_id).detalhe(dist_id))


@router.post("/distribuicoes/{dist_id}/maquinas/{machine_id}/tentar-de-novo")
def tentar_de_novo(dist_id: str, machine_id: str, db: Session = Depends(get_db),
                   user: Any = Depends(get_current_user)) -> Any:
    servico = _distribuicao_permitida(db, user, dist_id)
    try:
        servico.tentar_de_novo(dist_id, machine_id, int(user.id))
        db.commit()
    except DistribuicaoRecusada as exc:
        db.rollback()
        raise _recusa(exc) from exc
    except Exception:
        db.rollback()
        raise
    admitir_na_fila(db)
    return _explicado(montar_distribuicoes(db).detalhe(dist_id))


@router.post("/distribuicoes/{dist_id}/cancelar")
def cancelar(dist_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    servico = _distribuicao_permitida(db, user, dist_id)
    try:
        relatorio = servico.cancelar(dist_id, int(user.id))
        db.commit()
    except DistribuicaoRecusada as exc:
        db.rollback()
        raise _recusa(exc) from exc
    except Exception:
        db.rollback()
        raise
    return {**_explicado(montar_distribuicoes(db).detalhe(dist_id)), "relatorio": relatorio}


@router.get("/distribuicoes/{dist_id}/maquinas/{machine_id}/implantacao")
def implantacao(dist_id: str, machine_id: str, db: Session = Depends(get_db),
                user: Any = Depends(get_current_user)) -> Any:
    servico = _distribuicao_permitida(db, user, dist_id)
    try:
        chave, versao = servico.versao_na_maquina(dist_id, machine_id)
    except DistribuicaoRecusada as exc:
        raise _recusa(exc) from exc
    relatorio = montar_implantacoes(db).relatorio(machine_id, chave, versao)
    if relatorio is None:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "A máquina ainda não mandou o relatório da implantação.")
    for etapa in relatorio.get("etapas") or []:
        if isinstance(etapa, dict) and etapa.get("error_code"):
            etapa["erro_explicado"] = explicar(etapa["error_code"])
    return relatorio
