"""Inbox das mensagens do Agent: cada ``message_id`` é guardado uma vez.

A identidade de uma mensagem é ``{message_type, payload}`` (o ``sent_at`` muda a cada reenvio e não
conta). ``record_once`` diz o que fazer com ela:

- ``new``: primeira vez; processar.
- ``retry``: já chegou, mas o processamento não terminou (caiu no meio); processar de novo (os casos
  de uso são idempotentes).
- ``processed``: já processada; responder o mesmo ``portal.ack`` com ``duplicate: true``.

O mesmo ``message_id`` com outro conteúdo (ou de outro Agent): ``InboxPayloadConflictError``.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from modules.telemetry.infrastructure.orm.models import InboxMessageRecord

INBOX_NEW = "new"
INBOX_RETRY = "retry"
INBOX_PROCESSED = "processed"


class InboxPayloadConflictError(ValueError):
    pass


class SqlAlchemyInboxRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def record_once(self, message_id: str, source: str, source_id: str | None, message_type: str, payload: dict[str, Any],
                    envelope: dict[str, Any] | None = None) -> str:
        payload_hash = message_hash(message_type, payload)
        existing = self.db.get(InboxMessageRecord, message_id, with_for_update=True)
        if existing is not None:
            if existing.payload_hash != payload_hash or existing.source != source or existing.source_id != source_id:
                raise InboxPayloadConflictError("Same message_id was received with a different content.")
            if existing.status == "processed":
                return INBOX_PROCESSED
            existing.attempts = (existing.attempts or 0) + 1
            existing.processing_started_at = datetime.now(UTC)
            self.db.add(existing)
            self.db.flush()
            return INBOX_RETRY
        row = InboxMessageRecord(
            message_id=message_id,
            source=source,
            source_id=source_id,
            message_type=message_type,
            payload_hash=payload_hash,
            status="received",
            payload=envelope if envelope is not None else payload,
            processing_started_at=datetime.now(UTC),
            attempts=1,
        )
        self.db.add(row)
        self.db.flush()
        return INBOX_NEW

    def mark_processed(self, message_id: str) -> None:
        row = self.db.get(InboxMessageRecord, message_id)
        if row is None:
            return
        row.status = "processed"
        row.processed_at = datetime.now(UTC)
        self.db.add(row)
        self.db.flush()


def message_hash(message_type: str, payload: dict[str, Any]) -> str:
    encoded = json.dumps({"message_type": message_type, "payload": payload}, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
