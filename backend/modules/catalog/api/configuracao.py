"""Configuração da automação (Fase 4, 10/12/2026): a geral e a de cada máquina (por cima da geral).

Ver: quem vê a automação. Mudar: o mesmo que distribui (aprovar a automação e ``maquinas.gerenciar``).

- ``GET /automations/{id}/configuracao`` → ``{versao: {id, versao} | null, campos: [...], geral: {valores,
  atualizado_em, atualizado_por}, maquinas: [{maquina_id, nome, valores, atualizado_em, atualizado_por}]}``.
- ``PUT /automations/{id}/configuracao`` ``{valores}``: a geral.
- ``PUT /automations/{id}/configuracao/maquinas/{maquina_id}`` ``{valores}``: a da máquina.
- ``DELETE /automations/{id}/configuracao/maquinas/{maquina_id}``: tira a da máquina (vale a geral).

As três mudanças devolvem o mesmo corpo do GET; 422 com ``details.campos`` (``{chave: mensagem}``). Depois do commit,
as máquinas afetadas recebem uma revisão nova do estado desejado.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.api.authorization import ensure_automation_action, ensure_permission
from modules.access.api.authorization import exige_visao_tecnica
from modules.access.api.dependencies import get_current_user
from modules.catalog.application.configuracao import ConfiguracaoRecusada
from modules.catalog.infrastructure.configuracoes import atualizar_estado_desejado, montar_configuracoes

# ADR-082: aba técnica; quem não tem "Detalhes técnicos" não lê nem grava.
router = APIRouter(prefix="/automations/{automation_id}/configuracao", tags=["catalog"], dependencies=[Depends(exige_visao_tecnica())])


def _pode_mudar(db: Session, user: Any, automation_id: int) -> None:
    ensure_automation_action(db, user, automation_id, "can_approve")
    ensure_permission(db, user, "maquinas.gerenciar")


def _mudar(db: Session, automation_id: int, fazer: Any) -> dict[str, Any]:
    servico = montar_configuracoes(db)
    try:
        maquinas = fazer(servico)
        db.commit()
    except ConfiguracaoRecusada as exc:
        db.rollback()
        raise http_error(exc.status, exc.codigo, exc.mensagem, exc.detalhes) from exc
    except Exception:
        db.rollback()
        raise
    atualizar_estado_desejado(db, maquinas)
    return montar_configuracoes(db).ver(automation_id)


@router.get("")
def ver(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_view")
    try:
        return montar_configuracoes(db).ver(automation_id)
    except ConfiguracaoRecusada as exc:
        raise http_error(exc.status, exc.codigo, exc.mensagem, exc.detalhes) from exc


@router.put("")
def gravar_geral(automation_id: int, corpo: Any = Body(...), db: Session = Depends(get_db),
                 user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _pode_mudar(db, user, automation_id)
    return _mudar(db, automation_id, lambda s: s.gravar_geral(automation_id, corpo, int(user.id)))


@router.put("/maquinas/{machine_id}")
def gravar_da_maquina(automation_id: int, machine_id: str, corpo: Any = Body(...), db: Session = Depends(get_db),
                      user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _pode_mudar(db, user, automation_id)
    return _mudar(db, automation_id, lambda s: s.gravar_da_maquina(automation_id, machine_id, corpo, int(user.id)))


@router.delete("/maquinas/{machine_id}")
def apagar_da_maquina(automation_id: int, machine_id: str, db: Session = Depends(get_db),
                      user: Any = Depends(get_current_user)) -> dict[str, Any]:
    _pode_mudar(db, user, automation_id)
    return _mudar(db, automation_id, lambda s: s.apagar_da_maquina(automation_id, machine_id, int(user.id)))
