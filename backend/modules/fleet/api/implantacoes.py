"""Implantações da máquina (Fase 4, 10/12/2026): o último ``agent.implantacao.relatorio`` de cada versão.

- ``GET /maquinas/{id}/implantacoes`` (``maquinas.ver``) → ``[{chave, versao, situacao, etapa_atual,
  atualizada_em}]``, a mais recente primeiro. O relatório inteiro de uma versão sai pela distribuição
  (``GET /distribuicoes/{id}/maquinas/{maquina_id}/implantacao``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.fleet.infrastructure.implantacoes import montar_implantacoes
from modules.fleet.infrastructure.repositories.sqlalchemy_direct_instances import SqlAlchemyMachineStore

router = APIRouter(tags=["fleet"])

VER = [Depends(precisa("maquinas.ver", "maquinas.gerenciar"))]


@router.get("/maquinas/{machine_id}/implantacoes", dependencies=VER)
def implantacoes_da_maquina(machine_id: str, db: Session = Depends(get_db)) -> Any:
    if SqlAlchemyMachineStore(db).obter(machine_id) is None:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Máquina não encontrada.")
    return montar_implantacoes(db).da_maquina(machine_id)
