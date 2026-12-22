"""Esperas por uma pessoa abertas agora (ADR-094): a pausa ``pessoa`` de uma tentativa que segue rodando.

A pausa fica em ``attempt_pauses`` (motivo, item, início, fim); o motivo escrito, a orientação e o prazo vêm do próprio
evento ``pausa.iniciada``; o print é o último passo com imagem da mesma janela (o item da pausa). Só leitura: quem
mostra é Pendências, quem avisa são as notificações e quem para no prazo é a tarefa ``parar_esperas_vencidas``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.telemetry.infrastructure.orm.models import AttemptPauseRecord, ExecutionEventRecord, StepImageRecord
from modules.telemetry.infrastructure.repositories.sqlalchemy_painel import SqlAlchemyPainelReader

MOTIVO = "pessoa"
PRAZO_PADRAO_S = 600


def _evento(db: Session, tentativa: str, tipo: str, sequencia: int | None = None, limite: int = 1) -> list[dict[str, Any]]:
    consulta = (select(ExecutionEventRecord.payload)
                .where(ExecutionEventRecord.execution_attempt_id == tentativa,
                       ExecutionEventRecord.event_type == "automation.event",
                       ExecutionEventRecord.payload["type"].astext == tipo))
    if sequencia is not None:
        consulta = consulta.where(ExecutionEventRecord.payload["sequence"].astext == str(sequencia))
    return [p for p in db.scalars(consulta.order_by(ExecutionEventRecord.event_sequence.desc()).limit(limite)) if p]


def _print(db: Session, tentativa: str, item: str | None) -> str | None:
    """O ``imagem_id`` do último passo com imagem desta janela (sem item: o último da tentativa)."""
    for evento in _evento(db, tentativa, "passo", limite=40):
        corpo = evento.get("payload") or {}
        if corpo.get("imagem_id") and (item is None or corpo.get("item") == item):
            return str(corpo["imagem_id"])
    return None


def abertas(db: Session) -> list[dict[str, Any]]:
    rodando = {r["tentativa_id"]: r for r in SqlAlchemyPainelReader(db).rodando()}
    if not rodando:
        return []
    pausas = db.scalars(select(AttemptPauseRecord).where(
        AttemptPauseRecord.execution_attempt_id.in_(list(rodando)), AttemptPauseRecord.reason == MOTIVO,
        AttemptPauseRecord.ended_at.is_(None)).order_by(AttemptPauseRecord.started_at)).all()
    saida = []
    for pausa in pausas:
        r = rodando[pausa.execution_attempt_id]
        inicio = _evento(db, pausa.execution_attempt_id, "pausa.iniciada", pausa.start_sequence)
        corpo = (inicio[0].get("payload") if inicio else None) or {}
        prazo = int(corpo.get("prazo_s") or PRAZO_PADRAO_S)
        rotulo = next((i["rotulo"] for i in r["itens"] if i["chave"] == pausa.item_key), None)
        saida.append({
            "id": f"{pausa.execution_attempt_id}:{pausa.start_sequence}",
            "execucao_id": r["execucao_id"], "job_id": r["job_id"], "tentativa_id": pausa.execution_attempt_id,
            "automation_id": r["automation_id"], "automacao": r["automacao"], "maquina": r["maquina_nome"],
            "item": pausa.item_key, "item_rotulo": rotulo,
            "motivo": corpo.get("detalhe") or "A automação espera uma pessoa na máquina.",
            "orientacao": corpo.get("orientacao"), "prazo_s": prazo,
            "desde": pausa.started_at, "vence_em": pausa.started_at + timedelta(seconds=prazo),
            "imagem_id": _print(db, pausa.execution_attempt_id, pausa.item_key),
            "solicitante_id": _solicitante(db, r["execucao_id"]), "job_status": r["job_status"],
        })
    return saida


def _solicitante(db: Session, execution_id: str) -> int | None:
    from modules.orchestration.infrastructure.orm.models import OrchestrationExecutionRecord

    quem = db.scalar(select(OrchestrationExecutionRecord.requested_by).where(OrchestrationExecutionRecord.id == execution_id))
    return int(quem) if quem and str(quem).isdigit() else None  # agendamento e webhook não têm uma pessoa


def vencidas(db: Session, agora: datetime, folga: timedelta) -> list[dict[str, Any]]:
    """Esperas que passaram do prazo e da folga: a automação não parou sozinha (a que já está parando fica de fora)."""
    return [e for e in abertas(db) if agora >= e["vence_em"] + folga and e["job_status"] == "running"]


def print_da_espera(db: Session, chave: str) -> tuple[bytes, str] | None:
    """O print (tamanho médio) da espera ``<tentativa>:<sequência>``, para ir no e-mail; ``None`` se não houver."""
    from modules.storage.application.use_cases.objetos import LerObjeto
    from modules.storage.infrastructure.adapters import build_storage_adapters

    tentativa, _, sequencia = chave.rpartition(":")
    pausa = db.get(AttemptPauseRecord, (tentativa, int(sequencia))) if sequencia.isdigit() else None
    if pausa is None:
        return None
    imagem_id = _print(db, tentativa, pausa.item_key)
    registro = db.scalar(select(StepImageRecord).where(
        StepImageRecord.execution_attempt_id == tentativa, StepImageRecord.imagem_id == imagem_id,
        StepImageRecord.status == "pronta").limit(1)) if imagem_id else None
    objeto = (registro.media_id or registro.cheia_id) if registro is not None else None
    if objeto is None:
        return None
    storage = build_storage_adapters(db)
    try:
        return LerObjeto(storage.object_storage, storage.stored_objects).execute(objeto)
    except Exception:  # noqa: BLE001 - sem o print o aviso sai mesmo assim
        return None
