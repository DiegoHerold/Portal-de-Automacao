"""Artefatos (ADR-082): os arquivos que as automações entregaram, para a pessoa achar o que foi gerado.

Mesma regra da aba Arquivos da automação: só o que está disponível, sem as imagens dos passos, e só das
automações em que a pessoa tem ``ver_telas_e_logs`` (planilhas e TXT têm dados da folha). Cada arquivo vem
com a automação de origem, o item e a competência pedida; nunca o caminho, o objeto guardado ou o SHA-256.
Baixar é pela rota da automação (``/automations/{id}/arquivos/{arquivo}/baixar``), que audita.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import acesso_por_automacao, precisa
from modules.access.api.dependencies import get_current_user
from modules.access.domain.concessao import VER_TELAS_E_LOGS
from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord, CatalogAutomationVersionRecord
from modules.orchestration.domain.parametros import competencia
from modules.orchestration.infrastructure.orm.models import (
    ExecutionItemRecord,
    OrchestrationExecutionRecord,
    TaskExecutionRecord,
)
from modules.storage.api.arquivos_da_automacao import NAO_E_PASSO
from modules.storage.infrastructure.orm.models import ArtifactRecord

router = APIRouter(prefix="/artefatos", tags=["storage"])

TIPOS = {
    "planilha": ("%spreadsheet%", "%excel%", "%csv%"),
    "pdf": ("%pdf%",),
    "texto": ("text/plain%",),
    "imagem": ("image/%",),
}


def _automacoes_visiveis(db: Session, user: Any) -> dict[int, str]:
    acesso = acesso_por_automacao(db)
    linhas = db.execute(select(CatalogAutomationRecord.id, CatalogAutomationRecord.name)
                        .where(CatalogAutomationRecord.apagada_em.is_(None))
                        .order_by(CatalogAutomationRecord.name)).all()
    return {i: nome for i, nome in linhas if acesso.pode(user, i, VER_TELAS_E_LOGS)}


@router.get("", dependencies=[Depends(precisa("armazenamento.ver"))])
def listar(busca: str | None = Query(default=None, max_length=120), automacao: int | None = None,
           dias: int | None = Query(default=None, ge=1, le=3650), tipo: str | None = Query(default=None, max_length=20),
           antes: str | None = Query(default=None, max_length=40), limite: int = Query(default=50, ge=1, le=200),
           db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    visiveis = _automacoes_visiveis(db, user)
    filtro = [automacao] if automacao is not None else list(visiveis)
    filtro = [a for a in filtro if a in visiveis]
    if not filtro:
        return {"arquivos": [], "cursor": None, "automacoes": _lista(visiveis)}
    consulta = (select(ArtifactRecord, CatalogAutomationVersionRecord.automation_id, OrchestrationExecutionRecord.input)
                .join(TaskExecutionRecord, TaskExecutionRecord.id == ArtifactRecord.task_execution_id)
                .join(CatalogAutomationVersionRecord,
                      CatalogAutomationVersionRecord.id == TaskExecutionRecord.automation_version_id)
                .join(OrchestrationExecutionRecord, OrchestrationExecutionRecord.id == ArtifactRecord.execution_id)
                .where(CatalogAutomationVersionRecord.automation_id.in_(filtro), NAO_E_PASSO,
                       ArtifactRecord.status == "available"))
    if busca and busca.strip():
        termo = busca.strip()
        consulta = consulta.where(or_(ArtifactRecord.name.ilike(f"%{termo}%"),
                                     ArtifactRecord.artifact_metadata["item"].astext.ilike(f"%{termo}%")))
    if tipo:
        padroes = TIPOS.get(tipo)
        if padroes is None:
            raise HTTPException(status_code=422, detail=f"tipo: {', '.join(TIPOS)}.")
        consulta = consulta.where(or_(*(func.lower(ArtifactRecord.content_type).like(p) for p in padroes)))
    if dias:
        consulta = consulta.where(ArtifactRecord.created_at >= datetime.now(UTC) - timedelta(days=dias))
    if antes:
        try:
            consulta = consulta.where(ArtifactRecord.created_at < datetime.fromisoformat(antes))
        except ValueError:
            raise HTTPException(status_code=422, detail="antes: data inválida.") from None
    linhas = db.execute(consulta.order_by(ArtifactRecord.created_at.desc()).limit(limite)).all()
    rotulos = _rotulos(db, [(a.task_execution_id, (a.artifact_metadata or {}).get("item")) for a, _, _ in linhas])
    arquivos = []
    for a, automation_id, entrada in linhas:
        item = (a.artifact_metadata or {}).get("item")
        arquivos.append({
            "id": a.id, "nome": a.name, "tipo": a.content_type, "bytes": a.size_bytes,
            "quando": (a.uploaded_at or a.created_at).isoformat() if (a.uploaded_at or a.created_at) else None,
            "automation_id": automation_id, "automacao": visiveis.get(automation_id), "execucao_id": a.execution_id,
            "item": item, "item_nome": rotulos.get((a.task_execution_id, item)), "competencia": competencia(entrada),
        })
    return {"arquivos": arquivos, "cursor": linhas[-1][0].created_at.isoformat() if len(linhas) == limite else None,
            "automacoes": _lista(visiveis)}


def _lista(visiveis: dict[int, str]) -> list[dict[str, Any]]:
    return [{"id": i, "nome": n} for i, n in visiveis.items()]


def _rotulos(db: Session, chaves: list[tuple[str, Any]]) -> dict[tuple[str, str], str]:
    """O nome do item (a razão social da empresa...) pelo job e pela chave do item."""
    jobs = {job for job, item in chaves if item}
    if not jobs:
        return {}
    linhas = db.execute(select(ExecutionItemRecord.task_execution_id, ExecutionItemRecord.item_key, ExecutionItemRecord.label)
                        .where(ExecutionItemRecord.task_execution_id.in_(jobs))).all()
    return {(job, chave): rotulo for job, chave, rotulo in linhas if rotulo}
