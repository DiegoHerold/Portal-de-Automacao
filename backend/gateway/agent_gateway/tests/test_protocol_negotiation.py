from __future__ import annotations

import pytest

from gateway.agent_gateway.errors import ProtocolNegotiationFailed
from gateway.agent_gateway.outbound import portal_error
from gateway.agent_gateway.protocol_negotiation import MINIMUM_PROTOCOL_VERSION, negotiate_protocol
from modules.shared.infrastructure.contracts import PORTAL_TO_AGENT, validate_message


def test_protocol_negotiation_selects_supported_version() -> None:
    result = negotiate_protocol(["0.9", "1.0"])

    assert result.selected_protocol_version == "1.0"
    assert MINIMUM_PROTOCOL_VERSION == "1.0"


def test_protocol_negotiation_rejects_incompatible_agent() -> None:
    with pytest.raises(ProtocolNegotiationFailed, match="compatible"):
        negotiate_protocol(["0.8"])


def test_portal_error_envelope_is_versioned_and_addressed() -> None:
    envelope = portal_error("agt_1", "agi_1", "PAYLOAD_INVALID", "payload fora do schema", correlation_id="msg_original",
                            path="/payload/events")

    assert envelope["protocol_version"] == "1.0"
    assert envelope["message_id"].startswith("msg_")
    assert envelope["message_type"] == "portal.error"
    assert envelope["sent_at"].endswith("Z")
    assert envelope["agent_id"] == "agt_1"
    assert envelope["agent_instance_id"] == "agi_1"
    assert envelope["correlation_id"] == "msg_original"
    assert envelope["payload"] == {"code": "PAYLOAD_INVALID", "message": "payload fora do schema", "retryable": False,
                                   "fatal": False, "path": "/payload/events"}
    assert "causation_id" not in envelope
    assert validate_message(envelope, PORTAL_TO_AGENT) is None
