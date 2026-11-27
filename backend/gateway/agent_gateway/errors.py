"""Erros do gateway do Agent, com os códigos de ``contracts/errors/portal-error-codes.json``.

Cada código diz no contrato se é ``fatal`` (o Portal fecha a conexão depois do ``portal.error``, com o
código de ``fechamento``) e se é ``retryable`` (a mesma mensagem pode ser reenviada depois). Aqui não
se repete essa tabela: ela é lida do arquivo.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from modules.shared.infrastructure.contracts import CONTRACTS_ROOT

PORTAL_ERROR_CODES_FILE = CONTRACTS_ROOT / "errors" / "portal-error-codes.json"


@dataclass(frozen=True)
class PortalErrorCode:
    code: str
    fatal: bool
    retryable: bool
    close_code: int | None


@lru_cache(maxsize=1)
def portal_error_codes() -> dict[str, PortalErrorCode]:
    contrato = json.loads(PORTAL_ERROR_CODES_FILE.read_text(encoding="utf-8"))
    codigos: dict[str, PortalErrorCode] = {}
    for code in contrato["enum"]:
        regra = contrato["x-codigos"][code]
        codigos[code] = PortalErrorCode(code, bool(regra["fatal"]), bool(regra["retryable"]), regra.get("fechamento"))
    return codigos


class GatewayError(Exception):
    """Recusa de uma mensagem do Agent. Vira ``portal.error``; se o código é fatal, a conexão fecha."""

    code = "GATEWAY_INTERNAL_ERROR"

    def __init__(self, message: str = "", *, code: str | None = None, path: str | None = None,
                 retry_after_ms: int | None = None) -> None:
        super().__init__(message or (code or self.code))
        if code is not None:
            self.code = code
        if self.code not in portal_error_codes():
            raise ValueError(f"código de portal.error fora do contrato: {self.code}")
        self.message = (message or self.code)[:500]
        self.path = path[:200] if path else None
        self.retry_after_ms = retry_after_ms

    @property
    def rule(self) -> PortalErrorCode:
        return portal_error_codes()[self.code]

    @property
    def fatal(self) -> bool:
        return self.rule.fatal

    @property
    def close_code(self) -> int | None:
        return self.rule.close_code

    def payload(self) -> dict[str, Any]:
        return portal_error_payload(self.code, self.message, path=self.path, retry_after_ms=self.retry_after_ms)


def portal_error_payload(code: str, message: str, *, path: str | None = None,
                         retry_after_ms: int | None = None) -> dict[str, Any]:
    """Payload do ``portal.error`` (``fatal`` e ``retryable`` vêm do contrato do código)."""
    regra = portal_error_codes()[code]
    payload: dict[str, Any] = {"code": code, "message": message[:500], "retryable": regra.retryable, "fatal": regra.fatal}
    if retry_after_ms is not None:
        payload["retry_after_ms"] = max(0, int(retry_after_ms))
    if path:
        payload["path"] = path[:200]
    return payload


class AuthenticationFailed(GatewayError):
    code = "AUTHENTICATION_FAILED"


class HandshakeInvalid(GatewayError):
    code = "HANDSHAKE_INVALID"


class ProtocolNegotiationFailed(GatewayError):
    code = "PROTOCOL_NEGOTIATION_FAILED"


class EnvelopeValidationFailed(GatewayError):
    code = "ENVELOPE_INVALID"


class MessageTooLarge(GatewayError):
    code = "MESSAGE_TOO_LARGE"


class MessageTypeUnsupported(GatewayError):
    code = "MESSAGE_TYPE_NOT_SUPPORTED"
