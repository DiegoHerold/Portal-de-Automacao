"""O instalador do Agent que vem no projeto (30/11/2026): mostrar a versão e abrir o arquivo para baixar."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from modules.fleet.domain.instalador import (
    NOME_DA_DESCRICAO,
    NOME_DO_ARQUIVO,
    DescricaoDoInstalador,
    InstaladorInvalido,
    ler_descricao,
)
from modules.governance.domain.audit import AuditEvent


class InstaladorDoProjeto:
    def __init__(self, pasta: Path, auditoria: Any, agora: Callable[[], datetime]) -> None:
        self.pasta = pasta
        self.auditoria = auditoria
        self._agora = agora

    @property
    def arquivo(self) -> Path:
        return self.pasta / NOME_DO_ARQUIVO

    def descricao(self) -> DescricaoDoInstalador | None:
        """O que o ``instalador.json`` diz, se o arquivo está lá com o tamanho dele. ``None``: não há instalador."""
        descricao = self.pasta / NOME_DA_DESCRICAO
        if not descricao.is_file() or not self.arquivo.is_file():
            return None
        try:
            lida = ler_descricao(json.loads(descricao.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            return None
        return lida if self.arquivo.stat().st_size == lida.tamanho_bytes else None

    def abrir(self, user_id: int | None, ip: str | None = None) -> tuple[DescricaoDoInstalador, Path] | None:
        """O arquivo para baixar, só se o SHA-256 bate com o ``instalador.json``. Quem baixou vai para a auditoria."""
        descricao = self.descricao()
        if descricao is None:
            return None
        resumo = hashlib.sha256()
        with self.arquivo.open("rb") as arquivo:
            while pedaco := arquivo.read(1024 * 1024):
                resumo.update(pedaco)
        if resumo.hexdigest() != descricao.sha256:
            raise InstaladorInvalido("O instalador do projeto não confere com o instalador.json (SHA-256 diferente).")
        self.auditoria.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type="user", actor_id=str(user_id) if user_id else None,
                                         action="agent.instalador.baixado", resource_type="agent_instalador",
                                         resource_id=descricao.versao, metadata={"sha256": descricao.sha256}, ip=ip,
                                         occurred_at=self._agora()))
        return descricao, self.arquivo
