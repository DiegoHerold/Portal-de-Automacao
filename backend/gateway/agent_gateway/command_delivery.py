"""Entrega dos comandos do Portal ao Agent conectado.

A cada volta: vence o que passou da validade, separa os comandos que estão na vez desta instância
(oferta, commit e cancelamento só saem para a instância a que estão presos), marca ``sent`` com o
próximo reenvio adiado (5, 10, 20, 40, 60 s, com variação) e faz o commit ANTES de enviar: nenhuma
trava de banco fica aberta durante o envio. O envelope do comando é estável entre reenvios
(``message_id = msg_<command_id>``); só ``command.attempt`` e ``sent_at`` mudam.

Comando que sairia fora do contrato não sai: vira ``failed`` com ``CONTRACT_VIOLATION``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from gateway.agent_gateway.limits import GatewayLimits
from gateway.agent_gateway.outbound import PROTOCOL_VERSION, OutboundInvalid, check_outbound, utc_text
from modules.fleet.domain.comandos import VIOLACAO_DE_CONTRATO
from modules.fleet.infrastructure.adapters import build_fleet_adapters

logger = logging.getLogger(__name__)

# O laço de entrega acorda no próximo comando pronto, e no máximo a cada tantos segundos (comandos
# novos criados por outros processos entram por aqui).
MAX_WAIT_SECONDS = 2.0
MIN_WAIT_SECONDS = 0.05


def build_command_envelope(agent_id: str, agent_instance_id: str, protocol_version: str, command: Any,
                           *, sent_at: datetime | None = None) -> dict[str, Any]:
    bloco: dict[str, Any] = {
        "command_id": command.id,
        "command_sequence": command.command_sequence,
        "attempt": max(int(command.attempts or 0), 1),
        "expires_at": utc_text(command.expires_at),
    }
    if getattr(command, "supersedes", None):
        bloco["supersedes"] = command.supersedes
    return {
        "protocol_version": protocol_version,
        "message_id": f"msg_{command.id}",
        "message_type": command.message_type,
        "sent_at": utc_text(sent_at),
        "agent_id": agent_id,
        "agent_instance_id": agent_instance_id,
        "correlation_id": command.id,
        "command": bloco,
        "payload": dict(command.payload or {}),
    }


async def deliver_pending_commands(
    session_factory: Callable[[], Any],
    send: Callable[[dict[str, Any]], Awaitable[None]],
    agent_id: str,
    agent_instance_id: str,
    limits: GatewayLimits,
    *,
    protocol_version: str = PROTOCOL_VERSION,
    now: datetime | None = None,
    trava: asyncio.Lock | None = None,
) -> float:
    """Entrega o que está na vez e devolve quantos segundos esperar até a próxima volta. ``trava``: a do banco da conexão."""

    def separar() -> tuple[list[Any], datetime | None]:
        with session_factory() as db:
            commands_repo = build_fleet_adapters(db).commands
            commands_repo.expire_overdue(now, agent_id=agent_id)
            due = commands_repo.claim_for_delivery(agent_id, agent_instance_id, limits.max_pending_commands_per_agent, now)
            next_due = commands_repo.next_due_at(agent_id, agent_instance_id, now)
            db.commit()
            return due, next_due

    async with trava or asyncio.Lock():
        now = now or datetime.now(UTC)  # depois da trava: a espera não encurta o prazo do reenvio
        due, next_due = await asyncio.to_thread(separar)

    for command in due:
        envelope = build_command_envelope(agent_id, agent_instance_id, protocol_version, command, sent_at=now)
        try:
            check_outbound(envelope)
        except OutboundInvalid as exc:
            logger.error("comando %s (%s) fora do contrato; não sai: %s", command.id, command.message_type, exc)
            await asyncio.to_thread(_mark_failed, session_factory, command.id, f"{VIOLACAO_DE_CONTRATO}: {exc}")
            continue
        except Exception:
            await asyncio.to_thread(_mark_failed, session_factory, command.id, f"{VIOLACAO_DE_CONTRATO}: saída fora do contrato")
            raise
        await send(envelope)

    if next_due is None:
        return MAX_WAIT_SECONDS
    next_due = next_due.astimezone(UTC) if next_due.tzinfo is not None else next_due.replace(tzinfo=UTC)
    return min(MAX_WAIT_SECONDS, max(MIN_WAIT_SECONDS, (next_due - datetime.now(UTC)).total_seconds()))


def _mark_failed(session_factory: Callable[[], Any], command_id: str, reason: str) -> None:
    with session_factory() as db:
        build_fleet_adapters(db).commands.mark_failed(command_id, reason)
        db.commit()
