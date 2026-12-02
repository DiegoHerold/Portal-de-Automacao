from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from jose import jwt

from infrastructure.config import get_settings


class JwtTokenIssuer:
    def __init__(self) -> None:
        self.settings = get_settings()

    def create_access_token(self, subject: str, janela: str | None = None) -> str:
        """``janela``: a sessão da janela da máquina (só aquela máquina; ``modules/access/api/sessao_da_janela.py``)."""
        expire = datetime.now(UTC) + timedelta(minutes=self.settings.access_token_expire_minutes)
        return self._encode({"sub": subject, "exp": expire, **({"janela": janela} if janela else {})})

    def decode_access_token(self, token: str) -> dict[str, Any]:
        return jwt.decode(token, self.settings.secret_key, algorithms=[self.settings.algorithm])

    def _encode(self, payload: dict[str, Any]) -> str:
        return jwt.encode(payload, self.settings.secret_key, algorithm=self.settings.algorithm)

