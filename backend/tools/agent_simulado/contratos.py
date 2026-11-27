"""Conferência pelo contrato, com o mesmo validador do Portal (``contracts/`` lido direto, sem cópia).

- O que o simulador **envia** e não segue o contrato levanta ``ContractViolation``: o simulador não
  manda nada fora do contrato por engano (para mandar de propósito há ``AgentSimulado.enviar_cru``).
- O que o simulador **recebe** do Portal e não segue o contrato vira uma linha em ``violacoes`` (o
  teste exige a lista vazia no fim). Vale para as mensagens do WebSocket e para os documentos das
  rotas HTTPS do Agent.
"""

from __future__ import annotations

from typing import Any

from modules.shared.infrastructure.contracts import (
    AGENT_TO_PORTAL,
    PORTAL_TO_AGENT,
    ContractViolation,
    ensure_valid_message,
    limits,
    message_types,
    validate_document,
    validate_message,
)

__all__ = [
    "ContractViolation",
    "classe",
    "conferir_documento",
    "conferir_envio",
    "conferir_recebida",
    "limites",
]

ENROLLMENT_RESPONSE = "enrollment/v1/enrollment-response.schema.json"
CHALLENGE = "enrollment/v1/challenge.schema.json"
SESSION = "enrollment/v1/session.schema.json"
ATTEMPT_INPUT = "enrollment/v1/attempt-input.schema.json"
PORTAL_ERROR = "messages/portal-to-agent/portal-error.schema.json"


def conferir_envio(envelope: dict[str, Any]) -> None:
    """Mensagem do Agent para o Portal. Fora do contrato: ``ContractViolation``."""
    ensure_valid_message(envelope, AGENT_TO_PORTAL)


def conferir_recebida(envelope: Any, *, tamanho: int | None = None) -> str | None:
    """Mensagem do Portal para o Agent. Fora do contrato: o texto da violação; dentro: ``None``."""
    erro = validate_message(envelope, PORTAL_TO_AGENT, size_bytes=tamanho)
    if erro is None:
        return None
    tipo = envelope.get("message_type") if isinstance(envelope, dict) else None
    return f"{tipo}: {erro.code} {erro.path or '(raiz)'} {erro.message}"


def conferir_documento(schema: str, documento: Any, *, origem: str) -> str | None:
    """Documento de uma rota HTTPS do Agent (cadastro, desafio, sessão, entrada, recusa do WebSocket)."""
    erro = validate_document(schema, documento)
    if erro is None:
        return None
    return f"{origem}: {erro.code} {erro.path or '(raiz)'} {erro.message}"


def classe(message_type: str) -> str | None:
    """``controle``, ``comando`` ou ``evento`` (``messages/message-types.json``)."""
    tipo = message_types().get(message_type)
    return tipo.kind if tipo is not None else None


def limites() -> dict[str, Any]:
    """``protocol/v1/limits.json``."""
    return limits()


AGENT_PARA_PORTAL = AGENT_TO_PORTAL
PORTAL_PARA_AGENT = PORTAL_TO_AGENT
