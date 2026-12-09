"""Inventário da máquina (Fase 3, 09/12/2026): o último ``agent.profile.updated`` que o Agent dela mandou.

- ``GET /maquinas/{id}/inventario`` (``maquinas.ver``) → ``{maquina_id, observado_em, recebido_em, desatualizado (mais
  de 24 h), agent_versao, sistema: {...}, inventario: <o bloco do contrato como veio>}``; 404 sem inventário.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.fleet.domain.compatibilidade import desatualizado
from modules.fleet.infrastructure.inventarios import SqlAlchemyInventarios
from modules.fleet.infrastructure.repositories.sqlalchemy_direct_instances import SqlAlchemyMachineStore

router = APIRouter(tags=["fleet"])

VER = [Depends(precisa("maquinas.ver", "maquinas.gerenciar"))]


def sistema_do_perfil(perfil: dict[str, Any]) -> dict[str, Any]:
    discos = [{"nome": d.get("name"), "sistema_de_arquivos": d.get("file_system"), "total_mb": d.get("total_mb"),
               "livre_mb": d.get("free_mb")} for d in perfil.get("disk_volumes") or [] if isinstance(d, dict)]
    return {"nome": perfil.get("operating_system"), "versao": perfil.get("operating_system_version"),
            "build": perfil.get("operating_system_build"), "arquitetura": perfil.get("architecture"),
            "processador": perfil.get("cpu_model"), "nucleos_logicos": perfil.get("logical_processors"),
            "memoria_mb": perfil.get("total_memory_mb"), "discos": discos,
            "sessao_interativa": perfil.get("interactive_session_supported")}


@router.get("/maquinas/{machine_id}/inventario", dependencies=VER)
def inventario_da_maquina(machine_id: str, db: Session = Depends(get_db)) -> Any:
    if SqlAlchemyMachineStore(db).obter(machine_id) is None:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Máquina não encontrada.")
    inventarios = SqlAlchemyInventarios(db)
    guardado = inventarios.da_maquina(machine_id)
    if guardado is None:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Esta máquina ainda não mandou o inventário.")
    perfil = guardado.perfil
    return jsonable_encoder({
        "maquina_id": machine_id, "observado_em": guardado.observado_em, "recebido_em": guardado.recebido_em,
        "desatualizado": desatualizado(guardado.observado_em, datetime.now(UTC)),
        "agent_versao": inventarios.versao_do_agent(guardado.agent_id),
        "sistema": sistema_do_perfil(perfil),
        "inventario": perfil.get("inventario") if isinstance(perfil.get("inventario"), dict) else None,
    })
