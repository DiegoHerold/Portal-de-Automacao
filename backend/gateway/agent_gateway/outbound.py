"""Tudo o que o Portal manda ao Agent passa por aqui e é conferido contra ``contracts/``.

- ``portal_envelope``: envelope de controle (``agent.connected``, ``portal.ack``, ``portal.error``,
  ``portal.disconnect``). A identidade vai sempre (é a da sessão que abriu a conexão), ``sent_at`` em
  UTC com ``Z`` e ``correlation_id`` só quando há (nunca ``null``).
- ``check_outbound``: confere a mensagem pronta. Fora do contrato: ``OutboundInvalid`` (quem chamou
  decide: comando vira ``failed`` com ``CONTRACT_VIOLATION`` e não sai; ``portal.ack`` vira
  ``portal.error GATEWAY_INTERNAL_ERROR``). Com ``PORTAL_GATEWAY_SAIDA_ESTRITA=1`` (os testes ligam
  em ``backend/conftest.py``) levanta ``ContractViolation``: a violação quebra o teste.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from gateway.agent_gateway.errors import portal_error_payload
from modules.shared.infrastructure.contracts import PORTAL_TO_AGENT, ContractError, ContractViolation, validate_message

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "1.0"

# Tipos cuja saída fora do contrato só é registrada (e sai assim mesmo). Vazio desde o Pacote D da
# Fase 1: oferta, commit, cancelamento e o ack do artifact.created seguem o contrato. O teste
# test_saida_conforme.py::test_nenhuma_saida_em_transicao cobra que continue vazio.
OUTBOUND_IN_TRANSITION: frozenset[str] = frozenset()


class OutboundInvalid(Exception):
    def __init__(self, error: ContractError) -> None:
        super().__init__(f"{error.code} em {error.path or '(raiz)'}: {error.message}")
        self.error = error


def strict_outbound() -> bool:
    return os.environ.get("PORTAL_GATEWAY_SAIDA_ESTRITA", "").strip() in {"1", "true", "sim"}


def utc_text(value: datetime | None = None) -> str:
    """RFC 3339 em UTC com ``Z`` (hora sem fuso é tratada como UTC)."""
    value = value or datetime.now(UTC)
    value = value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def outbound_key(envelope: dict[str, Any]) -> str:
    """O tipo da mensagem; no ``portal.ack``, também o tipo respondido (``portal.ack/<tipo>``)."""
    message_type = str(envelope.get("message_type"))
    if message_type == "portal.ack":
        payload = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}
        return f"portal.ack/{payload.get('message_type')}"
    return message_type


def check_outbound(envelope: dict[str, Any]) -> None:
    """Confere a mensagem antes de sair. Ver o docstring do módulo."""
    error = validate_message(envelope, PORTAL_TO_AGENT)
    if error is None:
        return
    key = outbound_key(envelope)
    if key in OUTBOUND_IN_TRANSITION:
        logger.warning("saída fora do contrato em transição %s: %s %s", key, error.path, error.message)
        return
    logger.error("saída fora do contrato %s: %s %s", key, error.path, error.message)
    if strict_outbound():
        raise ContractViolation(error)
    raise OutboundInvalid(error)


def portal_envelope(message_type: str, payload: dict[str, Any], *, agent_id: str, agent_instance_id: str,
                    correlation_id: str | None = None, protocol_version: str = PROTOCOL_VERSION) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "protocol_version": protocol_version,
        "message_id": f"msg_{uuid4().hex}",
        "message_type": message_type,
        "sent_at": utc_text(),
        "agent_id": agent_id,
        "agent_instance_id": agent_instance_id,
        "payload": payload,
    }
    if correlation_id:
        envelope["correlation_id"] = correlation_id
    return envelope


def ack_payload(message_id: str, message_type: str, *, duplicate: bool, result: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"ok": True, "message_id": message_id, "message_type": message_type, "duplicate": duplicate}
    if result is not None:
        payload["result"] = result
    return payload


def portal_ack(agent_id: str, agent_instance_id: str, message_id: str, message_type: str, *, duplicate: bool,
               result: dict[str, Any] | None = None) -> dict[str, Any]:
    return portal_envelope("portal.ack", ack_payload(message_id, message_type, duplicate=duplicate, result=result),
                           agent_id=agent_id, agent_instance_id=agent_instance_id, correlation_id=message_id)


def portal_error(agent_id: str, agent_instance_id: str, code: str, message: str, *, correlation_id: str | None = None,
                 path: str | None = None, retry_after_ms: int | None = None) -> dict[str, Any]:
    payload = portal_error_payload(code, message, path=path, retry_after_ms=retry_after_ms)
    return portal_envelope("portal.error", payload, agent_id=agent_id, agent_instance_id=agent_instance_id,
                           correlation_id=correlation_id)


def portal_disconnect(agent_id: str, agent_instance_id: str, reason: str, *,
                      reconnect_after_seconds: int | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"reason": reason}
    if reconnect_after_seconds is not None:
        payload["reconnect_after_seconds"] = reconnect_after_seconds
    return portal_envelope("portal.disconnect", payload, agent_id=agent_id, agent_instance_id=agent_instance_id)


def json_safe(value: Any) -> Any:
    """Dataclasses, listas e datas no formato do protocolo (datas em UTC com ``Z``)."""
    if hasattr(value, "__dataclass_fields__"):
        return {key: json_safe(getattr(value, key)) for key in value.__dataclass_fields__}
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, datetime):
        return utc_text(value)
    return value
