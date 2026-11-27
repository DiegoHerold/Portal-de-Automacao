from __future__ import annotations


class FleetError(ValueError):
    """Base exception for Fleet application and domain rules."""


class AgentNotFoundError(FleetError):
    pass


class AgentDisabledError(FleetError):
    pass


class InvalidAgentStateTransition(FleetError):
    pass


class InvalidAgentInstanceError(FleetError):
    pass


class UnsupportedProtocolError(FleetError):
    pass


class MessageValidationError(FleetError):
    pass


class MessageTypeNotSupportedError(FleetError):
    pass


class AgentCommandNotFoundError(FleetError):
    """O comando citado não existe ou não é deste Agent."""
