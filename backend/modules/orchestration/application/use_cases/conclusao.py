"""Fim de uma tentativa, igual nos dois modos (direto e agente).

A situação que a automação declarou (``execucao.concluida`` no direto, ``result.situacao`` no
terminal do Agent) decide o status do job: ok e atenção concluem, erro falha, interrompida cancela.
A tentativa e o job fecham, as travas da máquina saem e a execução fecha quando era o último job.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

SITUACAO_PARA_STATUS = {"ok": "succeeded", "atencao": "succeeded", "erro": "failed", "interrompida": "cancelled"}
TERMINAIS = {"succeeded", "failed", "cancelled", "timed_out", "skipped"}


def situacao_geral(finais: list[str]) -> str:
    """Situação da execução quando todos os jobs terminaram. Parada por uma pessoa conta como
    cancelada (e não como falha), a menos que algum job tenha dado certo."""
    if all(s == "succeeded" for s in finais):
        return "succeeded"
    if any(s == "succeeded" for s in finais):
        return "partially_succeeded"
    return "cancelled" if any(s == "cancelled" for s in finais) else "failed"


def fechar_execucao(executions: Any, tasks: Any, execution_id: str, at: datetime) -> str | None:
    """Fecha a execução quando o último job terminou. Devolve a situação, ou None se algum segue."""
    finais = [t.status for t in tasks.list_for_execution(execution_id)]
    if not finais or not all(s in TERMINAIS for s in finais):
        return None
    execucao = executions.get(execution_id)
    if execucao is None:
        return None
    geral = situacao_geral(finais)
    executions.save(replace(execucao, status=geral, completed_at=execucao.completed_at or at))
    return geral


def concluir_tentativa(executions: Any, tasks: Any, attempts: Any, locks: Any, tentativa: Any, *, status: str,
                       resumo: str | None, at: datetime, campos_da_tentativa: dict[str, Any] | None = None) -> Any:
    """Fecha a tentativa com ``status``, solta as travas dela, fecha o job e, se era o último, a
    execução. Devolve o job salvo (ou None se o job sumiu). ``locks`` None: quem chamou solta as
    travas por conta própria (o gateway do Agent solta travas, reservas e lease juntos)."""
    attempts.save(replace(tentativa, status=status, completed_at=at,
                          error_message=resumo if status != "succeeded" else None, **(campos_da_tentativa or {})))
    if locks is not None:
        locks.release_for_attempt(tentativa.id, at, f"tentativa_{status}")
    tarefa = tasks.get(tentativa.task_execution_id)
    if tarefa is None:
        return None
    if status == "cancelled" and not resumo:
        resumo = "Parada a pedido." if tarefa.status == "cancelling" else None
    tarefa = tasks.save(replace(tarefa, status=status, completed_at=at,
                                failure_summary=resumo if status != "succeeded" else None))
    fechar_execucao(executions, tasks, tarefa.execution_id, at)
    return tarefa
