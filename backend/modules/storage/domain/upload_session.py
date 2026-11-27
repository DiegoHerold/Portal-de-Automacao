from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class UploadSessionStatus(StrEnum):
    INITIATED = "initiated"
    UPLOADING = "uploading"
    COMPLETED = "completed"
    ABORTED = "aborted"
    EXPIRED = "expired"
    FAILED = "failed"


OPENED_BY_AGENT = "agent"
OPENED_BY_USER = "user"


@dataclass(frozen=True)
class UploadSession:
    id: str
    stored_object_id: str
    upload_url: str | None
    status: UploadSessionStatus
    expected_size_bytes: int | None = None
    expected_sha256: str | None = None
    created_by: str | None = None
    created_at: datetime | None = None
    expires_at: datetime | None = None
    completed_at: datetime | None = None
    aborted_at: datetime | None = None
    # Dono da sessão: só quem abriu envia os bytes (o id da sessão não é credencial).
    opened_by_type: str = OPENED_BY_USER
    agent_id: str | None = None
    agent_instance_id: str | None = None

    def __post_init__(self) -> None:
        if self.expected_size_bytes is not None and self.expected_size_bytes < 0:
            raise ValueError("UploadSession expected_size_bytes cannot be negative.")
        if self.opened_by_type not in (OPENED_BY_AGENT, OPENED_BY_USER):
            raise ValueError("UploadSession opened_by_type must be agent or user.")
        if self.opened_by_type == OPENED_BY_AGENT and not (self.agent_id and self.agent_instance_id):
            raise ValueError("UploadSession opened by an Agent needs the Agent and the AgentInstance.")

    def belongs_to(self, *, agent_id: str | None = None, agent_instance_id: str | None = None,
                   user_id: str | None = None) -> bool:
        """Quem envia é quem abriu: o mesmo Agent e a mesma instância, ou a mesma pessoa."""
        if agent_id is not None:
            return (self.opened_by_type == OPENED_BY_AGENT and self.agent_id == agent_id
                    and self.agent_instance_id == agent_instance_id)
        if user_id is not None:
            return self.opened_by_type == OPENED_BY_USER and self.created_by == str(user_id)
        return False
