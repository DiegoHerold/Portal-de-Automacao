"""API das pendências (13/11/2026). Regras em ``aplicacao.py``.

- ``GET /pendencias``: as pendências aguardando, por execução, das automações que a pessoa vê.
- ``GET /pendencias/agora``: as automações esperando uma pessoa na máquina neste momento (ADR-094, ex.: CAPTCHA).
- ``GET /pendencias/avisos/{id}``: o aviso do e-mail (o botão "Continuar processo" leva aqui).
- ``POST /pendencias/avisos/{id}/continuar``: continua os itens do aviso que ainda aguardam.
- ``GET /pendencias/execucoes/{id}``, ``POST /pendencias/execucoes/{id}/continuar`` (``{"itens": [...]}``
  opcional): o mesmo pela execução, no Portal.
- ``POST /pendencias/execucoes/{id}/itens/{item}/acoes/{acao}`` (``{"linhas": [0, 2]}``, sem linhas = todas):
  uma ação da atenção (ex.: "Ignorar" a rubrica), gravada no cadastro do item. Pede "editar itens".
Já continuado: ``409`` com ``resolucao`` (quando, quem, por onde e a execução nova).
Formulário da automação (ADR-080, ``formulario`` em cada item):
- ``PUT /pendencias/execucoes/{id}/itens/{item}/respostas`` ``{"respostas": {"0": {"campo": valor}}}``: o rascunho;
  pede executar, confere só o preenchido e não grava no cadastro.
- ``continuar`` (nas duas rotas) aceita ``{"respostas": {item: {...}}}`` e confere o formulário inteiro: com erro,
  ``422`` ``error.code = RESPOSTAS_INVALIDAS`` e ``error.details.erros`` por item, linha e campo (nada é gravado).
- ``POST /pendencias/execucoes/{id}/cancelar`` ``{"motivo"}``: encerra sem devolver os itens à fila; pede executar.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.config import get_settings
from infrastructure.database import get_db
from modules.access.api.authorization import acesso_por_automacao
from modules.access.api.dependencies import get_current_user
from modules.orchestration.pendencias.aplicacao import (
    AcaoInvalida, JaResolvida, Pendencias, RespostasInvalidas, SemPendencia, SemPermissao,
)
from modules.orchestration.pendencias.repositorio import SqlAlchemyPendencias

router = APIRouter(prefix="/pendencias", tags=["orchestration"])


# Onde o SDK lê as respostas temporárias na continuação (``Automacao.respostas_da_pendencia``).
CHAVE_DAS_RESPOSTAS = "_respostas_da_pendencia"


def enfileirar_continuacao(db: Session) -> Any:
    """Uma execução nova só com os itens: o cadastro atual do item quando existe (o que a pessoa
    acabou de ajustar), senão o retrato do pedido original; os mesmos campos de entrada."""
    from sqlalchemy import select

    from modules.catalog.domain.itens import configuracao_de_trabalho
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
    from modules.catalog.infrastructure.repositories.sqlalchemy_itens import SqlAlchemyItemRegistry
    from modules.dispatch.api.fila import _mudou
    from modules.dispatch.infrastructure.adapters.fila import build_fila
    from modules.orchestration.application.use_cases.queue import FilaError

    def enfileirar(automation_id: int, execucao_original: str, chaves: list[str], solicitante: str,
                   respostas: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
        repo = SqlAlchemyPendencias(db)
        original = repo.execucao(execucao_original) or {}
        parametros = dict((original.get("input") or {}).get("parametros") or {})
        retrato = repo.itens_do_pedido(execucao_original)
        registro = SqlAlchemyItemRegistry(db)
        spec = registro.spec(automation_id)
        atuais = {r.chave: r for r in registro.selecionar(automation_id, chaves, False)} if spec is not None else {}
        itens = []
        for chave in chaves:
            if chave in atuais:
                r = atuais[chave]
                itens.append({"chave": r.chave, "rotulo": r.rotulo, "grupo": r.grupo_chave or r.chave, "atributos": dict(r.atributos or {}),
                              "configuracao": configuracao_de_trabalho(spec, dict(r.atributos or {}))})
            elif chave in retrato:
                antigo = retrato[chave]
                itens.append({k: antigo.get(k) for k in ("chave", "rotulo", "grupo", "atributos", "configuracao")})
            else:
                itens.append({"chave": chave, "rotulo": chave, "grupo": chave, "atributos": {}, "configuracao": {}})
        for item in itens:
            # ADR-080: as respostas que valem só nesta continuação vão nos atributos do retrato do pedido (livres no
            # contrato do Agent e no modo direto), numa chave reservada; o cadastro não muda. Uma chave antiga não fica.
            atributos = {k: v for k, v in (item.get("atributos") or {}).items() if k != CHAVE_DAS_RESPOSTAS}
            if (respostas or {}).get(item["chave"]):
                atributos[CHAVE_DAS_RESPOSTAS] = {"execucao": execucao_original, "linhas": respostas[item["chave"]]}
            item["atributos"] = atributos
        versao = db.scalar(select(CatalogAutomationVersionRecord.id).where(
            CatalogAutomationVersionRecord.automation_id == automation_id, CatalogAutomationVersionRecord.status == "published")
            .order_by(CatalogAutomationVersionRecord.id.desc()).limit(1))
        if versao is None:
            raise HTTPException(status_code=422, detail="A automação não tem versão publicada.")
        fila = build_fila(db)
        try:
            resultado = fila.enfileirar.execute(automation_version_id=versao, itens=itens, parametros=parametros, prioridade=None,
                                                solicitante=solicitante, now=datetime.now(UTC), origem="pendencia")
        except FilaError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        fila.transaction.commit()
        _mudou()
        return resultado

    return enfileirar


def pedir_email_do_portal(db: Session) -> Any:
    from modules.telemetry.correio.api import build_correio
    from modules.telemetry.correio.correio import Contexto, validar

    def pedir(para: list[str], assunto: str, corpo_html: str, execution_id: str, automation_id: int) -> Any:
        mensagem = validar({"para": para, "assunto": assunto, "html": corpo_html})
        return build_correio(db).pedir(Contexto(origem="portal", tipo="pendencia", automation_id=automation_id,
                                                execution_id=execution_id), mensagem)

    return pedir


def pendencias(db: Session) -> Pendencias:
    from modules.catalog.application.listas import ListaDoItem
    from modules.catalog.infrastructure.repositories.sqlalchemy_itens import SqlAlchemyItemRegistry
    from modules.governance.infrastructure.adapters import build_governance_adapters

    acesso = acesso_por_automacao(db)
    auditoria = build_governance_adapters(db).audit
    return Pendencias(SqlAlchemyPendencias(db), lambda user, aid, acao: acesso.pode(user, aid, acao), enfileirar_continuacao(db),
                      pedir_email_do_portal(db), get_settings().frontend_url, auditoria,
                      listas=ListaDoItem(SqlAlchemyItemRegistry(db), auditoria))


def _fazer(db: Session, acao: Any) -> Any:
    try:
        resultado = acao()
        db.commit()
        return resultado
    except SemPendencia as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SemPermissao as exc:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except RespostasInvalidas as exc:
        db.rollback()
        raise http_error(422, "RESPOSTAS_INVALIDAS", str(exc), {"erros": exc.erros}) from exc
    except AcaoInvalida as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except JaResolvida as exc:
        db.rollback()
        return JSONResponse(status_code=409, content=jsonable_encoder({"erro": str(exc), "resolucao": exc.resolucao}))


def esperando_agora(db: Session, user: Any) -> list[dict[str, Any]]:
    """Automações esperando uma pessoa na máquina agora (ADR-094, ex.: CAPTCHA), das automações que a pessoa vê.
    Somem sozinhas quando a pessoa resolve, quando a execução termina ou quando o prazo para a execução."""
    from modules.access.domain.concessao import CONTROLAR, VER_EXECUCOES, VER_TELAS_E_LOGS
    from modules.telemetry.infrastructure.repositories.esperas_por_pessoa import abertas

    acesso = acesso_por_automacao(db)
    saida = []
    for e in abertas(db):
        aid = e["automation_id"]
        if aid is None or not acesso.pode(user, aid, VER_EXECUCOES):
            continue
        tela = acesso.pode(user, aid, VER_TELAS_E_LOGS)
        saida.append({
            "id": e["id"], "execucao_id": e["execucao_id"], "automacao": {"id": aid, "nome": e["automacao"]},
            "maquina": e["maquina"], "item": e["item"], "item_rotulo": e["item_rotulo"], "motivo": e["motivo"],
            "orientacao": e["orientacao"], "prazo_s": e["prazo_s"], "desde": e["desde"], "vence_em": e["vence_em"],
            "imagem_id": e["imagem_id"] if tela else None, "pode_parar": acesso.pode(user, aid, CONTROLAR),
        })
    return saida


@router.get("")
def listar(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    return {"execucoes": _fazer(db, lambda: pendencias(db).listar(user))}


@router.get("/agora")
def agora(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """O que espera uma pessoa na máquina neste momento (ADR-094); a tela relê a cada 5 s."""
    return {"agora": esperando_agora(db, user)}


@router.get("/contagem")
def contagem(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, int]:
    """O número do menu: itens aguardando que a pessoa pode resolver, mais as esperas por uma pessoa agora."""
    return {"total": _fazer(db, lambda: pendencias(db).contar(user)) + len(esperando_agora(db, user))}


@router.get("/avisos/{aviso_id}")
def ver_aviso(aviso_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    return _fazer(db, lambda: pendencias(db).aviso(user, aviso_id))


def _respostas(corpo: dict[str, Any]) -> dict[str, Any]:
    respostas = corpo.get("respostas")
    if respostas is None:
        return {}
    if not isinstance(respostas, dict) or not all(isinstance(v, dict) for v in respostas.values()):
        raise HTTPException(status_code=422, detail="respostas: por item, as linhas com os campos.")
    return respostas


@router.post("/avisos/{aviso_id}/continuar")
def continuar_pelo_aviso(aviso_id: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
                         user: Any = Depends(get_current_user)) -> Any:
    respostas = _respostas(corpo)
    return _fazer(db, lambda: pendencias(db).continuar(user, aviso_id=aviso_id, via="email", respostas=respostas))


@router.get("/execucoes/{execution_id}")
def da_execucao(execution_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    return _fazer(db, lambda: pendencias(db).da_execucao(user, execution_id))


@router.post("/execucoes/{execution_id}/continuar")
def continuar_pela_execucao(execution_id: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
                            user: Any = Depends(get_current_user)) -> Any:
    itens = corpo.get("itens")
    if itens is not None and (not isinstance(itens, list) or not all(isinstance(i, str) for i in itens)):
        raise HTTPException(status_code=422, detail="itens: lista de chaves.")
    respostas = _respostas(corpo)
    return _fazer(db, lambda: pendencias(db).continuar(user, execution_id=execution_id, itens=itens, via="portal",
                                                       respostas=respostas))


@router.put("/execucoes/{execution_id}/itens/{item_key}/respostas")
def salvar_respostas(execution_id: str, item_key: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                     user: Any = Depends(get_current_user)) -> Any:
    return _fazer(db, lambda: pendencias(db).salvar_respostas(user, execution_id, item_key, corpo.get("respostas")))


@router.post("/execucoes/{execution_id}/cancelar")
def cancelar(execution_id: str, corpo: dict[str, Any] = Body(default={}), db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> Any:
    return _fazer(db, lambda: pendencias(db).cancelar(user, execution_id, str(corpo.get("motivo") or "")))


@router.post("/execucoes/{execution_id}/itens/{item_key}/acoes/{acao_id}")
def executar_acao(execution_id: str, item_key: str, acao_id: str, corpo: dict[str, Any] = Body(default={}),
                  db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    linhas = corpo.get("linhas")
    if linhas is not None and (not isinstance(linhas, list) or len(linhas) > 500):
        raise HTTPException(status_code=422, detail="linhas: lista com as posições na tabela (até 500).")
    return _fazer(db, lambda: pendencias(db).executar_acao(user, execution_id, item_key, acao_id, linhas))
