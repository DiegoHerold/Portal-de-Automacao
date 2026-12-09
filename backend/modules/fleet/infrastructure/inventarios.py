"""O último inventário de cada máquina (Fase 3, 09/12/2026): o ``agent.profile.updated`` como veio."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from modules.fleet.infrastructure.orm.models import AgentRecord, InventarioDeMaquinaRecord


@dataclass(frozen=True)
class InventarioGuardado:
    machine_id: str
    agent_id: str | None
    observado_em: datetime
    recebido_em: datetime
    perfil: dict[str, Any]


def _guardado(linha: InventarioDeMaquinaRecord) -> InventarioGuardado:
    return InventarioGuardado(linha.machine_id, linha.agent_id, linha.observado_em, linha.recebido_em, dict(linha.perfil))


class SqlAlchemyInventarios:
    def __init__(self, db: Session) -> None:
        self.db = db

    def guardar(self, machine_id: str, agent_id: str, observado_em: datetime, recebido_em: datetime,
                perfil: dict[str, Any]) -> None:
        """Fica o mais novo pelo ``observado_em`` (um perfil atrasado não apaga o de agora)."""
        valores = {"machine_id": machine_id, "agent_id": agent_id, "observado_em": observado_em,
                   "recebido_em": recebido_em, "perfil": perfil}
        comando = insert(InventarioDeMaquinaRecord).values(**valores)
        comando = comando.on_conflict_do_update(
            index_elements=[InventarioDeMaquinaRecord.machine_id],
            set_={k: comando.excluded[k] for k in ("agent_id", "observado_em", "recebido_em", "perfil")},
            where=InventarioDeMaquinaRecord.observado_em <= comando.excluded.observado_em)
        self.db.execute(comando)
        self.db.flush()

    def da_maquina(self, machine_id: str) -> InventarioGuardado | None:
        linha = self.db.get(InventarioDeMaquinaRecord, machine_id)
        return _guardado(linha) if linha is not None else None

    def das_maquinas(self, ids: list[str]) -> dict[str, InventarioGuardado]:
        if not ids:
            return {}
        linhas = self.db.scalars(select(InventarioDeMaquinaRecord).where(InventarioDeMaquinaRecord.machine_id.in_(ids)))
        return {linha.machine_id: _guardado(linha) for linha in linhas}

    def versao_do_agent(self, agent_id: str | None) -> str | None:
        if agent_id is None:
            return None
        return self.db.scalar(select(AgentRecord.current_version).where(AgentRecord.id == agent_id))
