"""Limites do WebSocket do Agent.

Fonte única: ``contracts/protocol/v1/limits.json`` (o Agent usa o mesmo arquivo e recebe o bloco
``websocket`` inteiro no ``agent.connected``). Só o que é interno do Portal vem da configuração:
quantos comandos sair por volta de entrega e o tempo sem mensagem nenhuma até soltar a conexão.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from infrastructure.config import get_settings
from modules.shared.infrastructure.contracts import limits as contract_limits


@dataclass(frozen=True)
class RateLimit:
    messages_per_second: int
    burst_messages: int
    bytes_per_second: int
    burst_bytes: int


@dataclass(frozen=True)
class GatewayLimits:
    max_frame_bytes: int
    max_message_bytes: int
    max_message_bytes_by_type: dict[str, int] = field(hash=False)
    max_capabilities_per_message: int
    max_events_per_batch: int
    rate_limit: RateLimit
    refusals_before_disconnect: int
    refusals_window_seconds: int
    handshake_timeout_seconds: int
    clock_skew_seconds: int
    # Internos do Portal (não vão para o Agent).
    max_pending_commands_per_agent: int = 50
    idle_timeout_seconds: int = 120

    def message_limit(self, message_type: str) -> int:
        return self.max_message_bytes_by_type.get(message_type, self.max_message_bytes)

    def websocket_block(self) -> dict[str, Any]:
        """O bloco ``websocket`` de ``limits.json``, como vai no ``agent.connected``."""
        return {
            "max_frame_bytes": self.max_frame_bytes,
            "max_message_bytes": self.max_message_bytes,
            "max_message_bytes_by_type": dict(self.max_message_bytes_by_type),
            "max_capabilities_per_message": self.max_capabilities_per_message,
            "max_events_per_batch": self.max_events_per_batch,
            "rate_limit": {
                "messages_per_second": self.rate_limit.messages_per_second,
                "burst_messages": self.rate_limit.burst_messages,
                "bytes_per_second": self.rate_limit.bytes_per_second,
                "burst_bytes": self.rate_limit.burst_bytes,
            },
            "refusals_before_disconnect": {
                "count": self.refusals_before_disconnect,
                "window_seconds": self.refusals_window_seconds,
            },
            "handshake_timeout_seconds": self.handshake_timeout_seconds,
            "clock_skew_seconds": self.clock_skew_seconds,
        }


def limits_from_contract(websocket: dict[str, Any], *, max_pending_commands_per_agent: int = 50,
                         idle_timeout_seconds: int = 120) -> GatewayLimits:
    taxa = websocket["rate_limit"]
    recusas = websocket["refusals_before_disconnect"]
    return GatewayLimits(
        max_frame_bytes=int(websocket["max_frame_bytes"]),
        max_message_bytes=int(websocket["max_message_bytes"]),
        max_message_bytes_by_type={str(k): int(v) for k, v in websocket["max_message_bytes_by_type"].items()},
        max_capabilities_per_message=int(websocket["max_capabilities_per_message"]),
        max_events_per_batch=int(websocket["max_events_per_batch"]),
        rate_limit=RateLimit(
            messages_per_second=int(taxa["messages_per_second"]),
            burst_messages=int(taxa["burst_messages"]),
            bytes_per_second=int(taxa["bytes_per_second"]),
            burst_bytes=int(taxa["burst_bytes"]),
        ),
        refusals_before_disconnect=int(recusas["count"]),
        refusals_window_seconds=int(recusas["window_seconds"]),
        handshake_timeout_seconds=int(websocket["handshake_timeout_seconds"]),
        clock_skew_seconds=int(websocket["clock_skew_seconds"]),
        max_pending_commands_per_agent=max_pending_commands_per_agent,
        idle_timeout_seconds=idle_timeout_seconds,
    )


def load_gateway_limits() -> GatewayLimits:
    settings = get_settings()
    return limits_from_contract(
        contract_limits()["websocket"],
        max_pending_commands_per_agent=settings.agent_gateway_max_pending_commands_per_agent,
        idle_timeout_seconds=settings.agent_gateway_idle_timeout_seconds,
    )
