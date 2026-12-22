"""A distribuição aberta de cada automação (ADR-095): a que está em configuração (rascunho), distribuindo ou com
pendências. É o que a aba temporária "Distribuição" e o indicador da automação mostram.

Uma por automação: o rascunho é um só (a chave é a automação) e não se começa outra enquanto uma distribui. A
concluída e a cancelada fecham sozinhas; a com pendências fica até alguém encerrar (ou começar outra).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from modules.fleet.domain import distribuicao as dominio
from modules.fleet.infrastructure.orm.models import (
    DistribuicaoMaquinaRecord,
    DistribuicaoRascunhoRecord,
    DistribuicaoRecord,
)

CONFIGURACAO, DISTRIBUINDO, PENDENCIAS = "configuracao", "distribuindo", "pendencias"
ETAPAS = ("escolha", "confirmacao")
MAXIMO_DE_FILTROS = 20


class DistribuicaoAbertaRecusada(ValueError):
    def __init__(self, mensagem: str, status: int = 409, codigo: str = "DISTRIBUICAO_ABERTA",
                 detalhes: dict[str, Any] | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem, self.status, self.codigo, self.detalhes = mensagem, status, codigo, detalhes or {}


def _iso(momento: datetime | None) -> str | None:
    return dominio.iso(momento) if momento else None


def _nome(db: Session, user_id: int | None) -> str | None:
    if user_id is None:
        return None
    from modules.access.infrastructure.orm.models import AccessUserRecord

    linha = db.execute(select(AccessUserRecord.name, AccessUserRecord.email).where(AccessUserRecord.id == user_id)).first()
    return (linha.name or linha.email) if linha is not None else None


def _distribuicoes_vivas(db: Session, automation_ids: Iterable[int] | None) -> list[tuple[DistribuicaoRecord, list[str]]]:
    consulta = select(DistribuicaoRecord).where(DistribuicaoRecord.cancelada_em.is_(None),
                                                DistribuicaoRecord.encerrada_em.is_(None))
    if automation_ids is not None:
        consulta = consulta.where(DistribuicaoRecord.automation_id.in_(list(automation_ids)))
    dists = list(db.scalars(consulta.order_by(DistribuicaoRecord.criada_em.desc())))
    if not dists:
        return []
    estados: dict[str, list[str]] = {}
    for dist_id, estado in db.execute(select(DistribuicaoMaquinaRecord.distribuicao_id, DistribuicaoMaquinaRecord.estado)
                                      .where(DistribuicaoMaquinaRecord.distribuicao_id.in_([d.id for d in dists]))).all():
        estados.setdefault(dist_id, []).append(estado)
    return [(d, estados.get(d.id, [])) for d in dists]


def abertas(db: Session, automation_ids: Iterable[int] | None = None) -> dict[int, dict[str, Any]]:
    """A distribuição aberta de cada automação. Distribuindo vale mais que a configuração, que vale mais que a com
    pendências (começar outra é o jeito de seguir em frente)."""
    saida: dict[int, dict[str, Any]] = {}
    pendencias: dict[int, dict[str, Any]] = {}
    for dist, estados in _distribuicoes_vivas(db, automation_ids):
        situacao = dominio.situacao(estados, cancelada=False)
        resumo = {"distribuicao_id": dist.id, "versao_id": dist.automation_version_id, "versao": dist.versao,
                  "prontas": sum(1 for e in estados if e == dominio.PRONTA),
                  "falhas": sum(1 for e in estados if e in dominio.PODEM_TENTAR_DE_NOVO),
                  "aguardando": sum(1 for e in estados if e == dominio.AGUARDANDO_CONFIGURACAO),
                  "total": sum(1 for e in estados if e != dominio.CANCELADA), "desde": _iso(dist.criada_em),
                  "por": dist.criada_por}
        if situacao == dominio.EM_ANDAMENTO and dist.automation_id not in saida:
            saida[dist.automation_id] = {"tipo": DISTRIBUINDO, **resumo}
        elif situacao == dominio.COM_PROBLEMAS and dist.automation_id not in pendencias:
            pendencias[dist.automation_id] = {"tipo": PENDENCIAS, **resumo}
    consulta = select(DistribuicaoRascunhoRecord)
    if automation_ids is not None:
        consulta = consulta.where(DistribuicaoRascunhoRecord.automation_id.in_(list(automation_ids)))
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

    for r in db.scalars(consulta):
        if r.automation_id in saida:
            continue
        versao = db.get(CatalogAutomationVersionRecord, r.automation_version_id)
        saida[r.automation_id] = {"tipo": CONFIGURACAO, "distribuicao_id": None, "versao_id": r.automation_version_id,
                                  "versao": getattr(versao, "version", None), "prontas": 0, "falhas": 0,
                                  "aguardando": 0, "total": len(r.maquinas or []), "desde": _iso(r.criado_em),
                                  "por": r.criado_por}
    for automation_id, resumo in pendencias.items():
        saida.setdefault(automation_id, resumo)
    return saida


def rascunho(db: Session, automation_id: int) -> dict[str, Any] | None:
    r = db.get(DistribuicaoRascunhoRecord, automation_id)
    if r is None:
        return None
    return {"automation_id": r.automation_id, "versao_id": r.automation_version_id, "maquinas": list(r.maquinas or []),
            "filtros": dict(r.filtros or {}), "etapa": r.etapa, "criado_em": _iso(r.criado_em),
            "atualizado_em": _iso(r.atualizado_em), "criado_por": _nome(db, r.criado_por),
            "atualizado_por": _nome(db, r.atualizado_por)}


def _conferir(corpo: Mapping[str, Any]) -> tuple[int, list[str], dict[str, str], str]:
    versao_id = corpo.get("versao_id")
    if not isinstance(versao_id, int) or isinstance(versao_id, bool) or versao_id < 1:
        raise DistribuicaoAbertaRecusada("Informe a versão (versao_id).", 422, "VALIDATION_ERROR")
    maquinas = corpo.get("maquinas") or []
    if not isinstance(maquinas, list) or len(maquinas) > dominio.MAXIMO_DE_MAQUINAS \
            or not all(isinstance(m, str) and 0 < len(m) <= 80 for m in maquinas):
        raise DistribuicaoAbertaRecusada("Lista de máquinas inválida.", 422, "VALIDATION_ERROR")
    filtros = corpo.get("filtros") or {}
    if not isinstance(filtros, dict) or len(filtros) > MAXIMO_DE_FILTROS:
        raise DistribuicaoAbertaRecusada("Filtros inválidos.", 422, "VALIDATION_ERROR")
    filtros = {str(k)[:40]: str(v)[:120] for k, v in filtros.items() if isinstance(v, str | int | float)}
    etapa = corpo.get("etapa") or "escolha"
    if etapa not in ETAPAS:
        raise DistribuicaoAbertaRecusada("Etapa inválida.", 422, "VALIDATION_ERROR")
    return versao_id, list(dict.fromkeys(maquinas)), filtros, str(etapa)


def guardar_rascunho(db: Session, automation_id: int, corpo: Mapping[str, Any], user_id: int | None,
                     agora: datetime | None = None) -> dict[str, Any]:
    """Guarda a configuração (a cada mudança). Recusa enquanto outra distribuição desta automação distribui."""
    versao_id, maquinas, filtros, etapa = _conferir(corpo)
    distribuindo = abertas(db, [automation_id]).get(automation_id)
    if distribuindo and distribuindo["tipo"] == DISTRIBUINDO:
        raise DistribuicaoAbertaRecusada("Esta automação já está distribuindo uma versão. Acompanhe na aba "
                                         "Distribuição; outra começa quando ela terminar.", 409,
                                         "DISTRIBUICAO_EM_ANDAMENTO",
                                         {"distribuicao_id": distribuindo["distribuicao_id"]})
    agora = agora or datetime.now(UTC)
    r = db.get(DistribuicaoRascunhoRecord, automation_id)
    if r is None:
        r = DistribuicaoRascunhoRecord(automation_id=automation_id, criado_por=user_id, criado_em=agora)
        db.add(r)
    r.automation_version_id = versao_id
    r.maquinas, r.filtros, r.etapa = maquinas, filtros, etapa
    r.atualizado_por, r.atualizado_em = user_id, agora
    db.flush()
    return rascunho(db, automation_id) or {}


def descartar_rascunho(db: Session, automation_id: int) -> bool:
    return bool(db.execute(delete(DistribuicaoRascunhoRecord)
                           .where(DistribuicaoRascunhoRecord.automation_id == automation_id)).rowcount)


def conferir_antes_de_criar(db: Session, automation_id: int) -> None:
    """Começar uma distribuição: não pode haver outra desta automação distribuindo."""
    aberta = abertas(db, [automation_id]).get(automation_id)
    if aberta and aberta["tipo"] == DISTRIBUINDO:
        raise DistribuicaoAbertaRecusada("Esta automação já está distribuindo uma versão. Acompanhe na aba "
                                         "Distribuição; outra começa quando ela terminar.", 409,
                                         "DISTRIBUICAO_EM_ANDAMENTO", {"distribuicao_id": aberta["distribuicao_id"]})


def depois_de_criar(db: Session, automation_id: int, nova: str, user_id: int | None,
                    agora: datetime | None = None) -> None:
    """A distribuição começou: o rascunho sai e as com pendências desta automação ficam encerradas (a nova segue)."""
    agora = agora or datetime.now(UTC)
    descartar_rascunho(db, automation_id)
    for dist, estados in _distribuicoes_vivas(db, [automation_id]):
        if dist.id != nova and dominio.situacao(estados, cancelada=False) in (dominio.COM_PROBLEMAS, dominio.CONCLUIDA):
            dist.encerrada_em, dist.encerrada_por = agora, user_id
    db.flush()


def encerrar(db: Session, dist_id: str, user_id: int | None, agora: datetime | None = None) -> None:
    """Fecha uma distribuição que já acabou (com pendências aceitas). A que ainda distribui é cancelada antes."""
    dist = db.get(DistribuicaoRecord, dist_id)
    if dist is None:
        raise DistribuicaoAbertaRecusada("Distribuição não encontrada.", 404, "NOT_FOUND")
    estados = [e for (e,) in db.execute(select(DistribuicaoMaquinaRecord.estado)
                                        .where(DistribuicaoMaquinaRecord.distribuicao_id == dist_id)).all()]
    if dominio.situacao(estados, cancelada=dist.cancelada_em is not None) == dominio.EM_ANDAMENTO:
        raise DistribuicaoAbertaRecusada("Ainda há máquinas na fila ou preparando. Cancele a fila antes de encerrar.",
                                         409, "DISTRIBUICAO_EM_ANDAMENTO")
    if dist.encerrada_em is None:
        dist.encerrada_em, dist.encerrada_por = agora or datetime.now(UTC), user_id
        db.flush()


def maquinas_para_tentar_de_novo(db: Session, dist_id: str) -> list[str]:
    """As máquinas que falharam, não atendem ou foram bloqueadas (as que já receberam a versão ficam de fora)."""
    return [m for (m,) in db.execute(select(DistribuicaoMaquinaRecord.machine_id).where(
        DistribuicaoMaquinaRecord.distribuicao_id == dist_id,
        DistribuicaoMaquinaRecord.estado.in_(dominio.PODEM_TENTAR_DE_NOVO))).all()]
