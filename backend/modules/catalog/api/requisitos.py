"""Requisitos da automação (Agent 0.5.0, 10/12/2026): as variáveis de ambiente e os segredos que ela usa.

Ver: quem vê a automação. Preencher: quem aprova a automação e gerencia segredos (``segredos.gerenciar``).

- ``GET /automations/{id}/requisitos`` → a análise da versão mais nova, o plano (cada variável e de qual campo de
  qual segredo vem), a situação de cada segredo (que campos têm valor; o valor só dos visíveis), o que falta
  (``faltando``, ``pronto``) e o mesmo por máquina que recebeu a automação.
- ``PUT /automations/{id}/requisitos`` ``{decisoes?, valores?: {segredo: {campo: valor}}, maquina_id?}``: grava as
  decisões e os valores (vazio mantém o atual); com ``maquina_id``, os valores valem só naquela máquina. Todo segredo
  em uso fica ligado à automação. Devolve o mesmo corpo do GET; depois do commit, as máquinas recebem uma revisão nova
  do estado desejado (o Agent refaz os testes de prontidão com os valores novos).
- ``POST /automations/{id}/requisitos/env`` ``{texto, aplicar?, substituir?, ignorar?}``: lê um ``.env`` colado ou
  escolhido na tela. Sem ``aplicar``, só a prévia (o que acontece com cada variável; nunca os valores); com ``aplicar``,
  grava pelo mesmo caminho do PUT e devolve ``requisitos`` (o corpo do GET). Mesmas permissões do PUT.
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
from modules.catalog.application.requisitos import RequisitosRecusados
from modules.catalog.infrastructure.configuracoes import atualizar_estado_desejado
from modules.catalog.infrastructure.requisitos import montar_requisitos

# ADR-082: aba técnica; quem não tem "Detalhes técnicos" não lê nem grava.
router = APIRouter(prefix="/automations/{automation_id}/requisitos", tags=["catalog"], dependencies=[Depends(exige_visao_tecnica())])


@router.get("")
def ver(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_view")
    try:
        return montar_requisitos(db).ver(automation_id)
    except RequisitosRecusados as exc:
        raise http_error(exc.status, exc.codigo, exc.mensagem) from exc


@router.put("")
def gravar(automation_id: int, corpo: Any = Body(...), db: Session = Depends(get_db),
           user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    ensure_permission(db, user, "segredos.gerenciar")
    try:
        maquinas = montar_requisitos(db).gravar(automation_id, corpo, user)
        db.commit()
    except RequisitosRecusados as exc:
        db.rollback()
        raise http_error(exc.status, exc.codigo, exc.mensagem) from exc
    except Exception:
        db.rollback()
        raise
    atualizar_estado_desejado(db, maquinas)
    return montar_requisitos(db).ver(automation_id)


@router.post("/env")
def importar_env(automation_id: int, corpo: Any = Body(...), db: Session = Depends(get_db),
                 user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    ensure_permission(db, user, "segredos.gerenciar")
    try:
        saida, maquinas = montar_requisitos(db).importar_env(automation_id, corpo, user)
        db.commit()
    except RequisitosRecusados as exc:
        db.rollback()
        raise http_error(exc.status, exc.codigo, exc.mensagem) from exc
    except Exception:
        db.rollback()
        raise
    if isinstance(corpo, dict) and corpo.get("aplicar") is True:
        atualizar_estado_desejado(db, maquinas)
        saida["requisitos"] = montar_requisitos(db).ver(automation_id)
    return saida

