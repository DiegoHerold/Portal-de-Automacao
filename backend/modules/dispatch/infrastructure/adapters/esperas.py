"""Reserva do prazo da espera por uma pessoa (ADR-094).

Quem encerra no prazo é a própria automação (o SDK levanta ``PessoaNaoResolveu``). Se ela seguir parada depois do prazo
e de mais ``FOLGA`` (processo travado, SDK antigo), o Portal para a execução agora, como o "Parar" da tela, com o motivo.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

FOLGA = timedelta(seconds=60)


def motivo_do_prazo(espera: dict[str, Any]) -> str:
    minutos = max(int(espera["prazo_s"]) // 60, 1)
    return f"Ninguém resolveu em {minutos} min: {espera['motivo']}"[:300]


def parar_esperas_vencidas(db: Session, agora: datetime | None = None) -> list[str]:
    """Para as execuções com espera por pessoa vencida. Devolve os ids das execuções paradas."""
    from modules.dispatch.infrastructure.adapters.fila import build_parar
    from modules.orchestration.application.use_cases.queue import FilaError
    from modules.telemetry.infrastructure.repositories.esperas_por_pessoa import vencidas

    agora = agora or datetime.now(UTC)

    def cancelar_no_agent(execucao: str, razao: str | None, modo: str = "agora") -> object:
        from modules.dispatch.infrastructure.adapters import build_dispatch_adapters
        from modules.orchestration.application.dto import ActorDTO
        from modules.orchestration.application.use_cases.resilience import RequestExecutionCancellation

        d = build_dispatch_adapters(db)
        return RequestExecutionCancellation(d.executions, d.tasks, d.attempts, d.cancellation_requests, d.commands,
                                            d.reservations, d.locks, d.leases, d.outbox, d.transaction).execute(
            execucao, actor=ActorDTO(actor_type="system", actor_id="espera_por_pessoa"),
            reason=razao or "espera por pessoa vencida", modo=modo)

    paradas: list[str] = []
    for espera in vencidas(db, agora, FOLGA):
        if espera["execucao_id"] in paradas:
            continue
        try:
            build_parar(db, cancelar_no_agent).execute(execution_id=espera["execucao_id"], modo="agora",
                                                       motivo=motivo_do_prazo(espera), now=agora)
            db.commit()
            paradas.append(espera["execucao_id"])
        except (FilaError, LookupError):
            db.rollback()  # já terminou ou já está parando
        except Exception:  # noqa: BLE001 - uma execução não impede as outras
            db.rollback()
            logger.exception("não deu para parar a execução %s com a espera vencida", espera["execucao_id"])
    return paradas
