"""Dados e persistência da automação (ADR-071): a aba Dados.

Ver: quem vê a automação. Mudar: quem aprova a automação (``can_approve``).

- ``GET /automations/{id}/dados`` → a declaração da versão mais nova (``persistencia`` e as rotinas de ``manutencao``),
  o conjunto (identidade, tecnologia, estrutura, principal, compatibilidade), cada máquina (papel, conectada, bloqueio,
  o que a última validação leu de dentro dos dados), as operações com os passos, os backups (local, tamanho, hash,
  validação), as pendências e ``pode_mudar``. Nenhum conteúdo de dados.
- ``PUT /automations/{id}/dados/maquinas/{machine_id}`` ``{papel}``: principal (sem principal ainda), usa_principal
  (banco por rede) ou copia.
- ``POST /automations/{id}/dados/operacoes`` ``{tipo, maquina_id?, destino_id?, caminho?, backup_id?, substituir?,
  estrutura_alvo?, local?, testar?}``: começa uma operação; os passos vão ao Agent.
- ``POST /automations/{id}/dados/operacoes/{operacao_id}/cancelar``: roda a recuperação (desbloqueia a origem, apaga
  os temporários).
- ``PUT /automations/{id}/dados/backup-automatico`` ``{ativo, intervalo_horas, retencao_dias, testar, local?}``.
- ``PUT /automations/{id}/dados/preparacao`` ``{maquina_id, tipo: inicializar|importar|restaurar, caminho?, backup_id?}``
  (ADR-073): a máquina que fica com os dados e como prepará-los, antes de a versão chegar; o Portal inicia a operação
  quando a versão fica instalada lá. ``DELETE`` desfaz a escolha. Devolve o corpo do GET.

Depois do commit, as máquinas afetadas recebem o estado desejado novo.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.api.authorization import ensure_automation_action
from modules.access.api.dependencies import get_current_user
from modules.storage.dados.dominio import DadosRecusados
from modules.storage.dados.repositorio import _estado_desejado, montar_dados

router = APIRouter(prefix="/automations/{automation_id}/dados", tags=["storage"])


def _executar(db: Session, acao: Any) -> Any:
    try:
        resultado = acao()
        db.commit()
    except DadosRecusados as exc:
        db.rollback()
        raise http_error(exc.status, exc.codigo, exc.mensagem) from exc
    except Exception:
        db.rollback()
        raise
    return resultado


@router.get("")
def ver(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_view")
    servico = montar_dados(db)
    efeito = _executar(db, lambda: servico.sincronizar(automation_id))
    _estado_desejado(db, efeito)
    try:
        resposta = servico.ver(automation_id)
    except DadosRecusados as exc:
        raise http_error(exc.status, exc.codigo, exc.mensagem) from exc
    try:
        ensure_automation_action(db, user, automation_id, "can_approve")
        resposta["pode_mudar"] = True
    except HTTPException:
        resposta["pode_mudar"] = False
    return resposta


@router.put("/maquinas/{machine_id}")
def definir_papel(automation_id: int, machine_id: str, corpo: Any = Body(...), db: Session = Depends(get_db),
                  user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    papel = corpo.get("papel") if isinstance(corpo, dict) else None
    servico = montar_dados(db)
    efeito = _executar(db, lambda: servico.definir_papel(automation_id, machine_id, str(papel or ""), user))
    _estado_desejado(db, efeito)
    return servico.ver(automation_id)


@router.post("/operacoes", status_code=201)
def iniciar(automation_id: int, corpo: Any = Body(...), db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    servico = montar_dados(db)
    operacao, efeito = _executar(db, lambda: servico.iniciar(automation_id, corpo, user))
    _estado_desejado(db, efeito)
    return operacao


@router.post("/operacoes/{operacao_id}/cancelar")
def cancelar(automation_id: int, operacao_id: str, db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    servico = montar_dados(db)
    efeito = _executar(db, lambda: servico.cancelar(automation_id, operacao_id, user))
    _estado_desejado(db, efeito)
    return servico.ver(automation_id)


@router.put("/backup-automatico")
def backup_automatico(automation_id: int, corpo: Any = Body(...), db: Session = Depends(get_db),
                      user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    servico = montar_dados(db)
    _executar(db, lambda: servico.politica_de_backup(automation_id, corpo, user))
    return servico.ver(automation_id)


@router.put("/preparacao")
def definir_preparacao(automation_id: int, corpo: Any = Body(...), db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    servico = montar_dados(db)
    efeito = _executar(db, lambda: servico.definir_preparacao(automation_id, corpo, user))
    _estado_desejado(db, efeito)
    return servico.ver(automation_id)


@router.delete("/preparacao")
def remover_preparacao(automation_id: int, db: Session = Depends(get_db),
                       user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_action(db, user, automation_id, "can_approve")
    servico = montar_dados(db)
    _executar(db, lambda: servico.remover_preparacao(automation_id, user))
    return servico.ver(automation_id)

