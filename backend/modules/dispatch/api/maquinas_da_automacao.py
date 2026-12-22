"""As máquinas de uma automação, em ordem de preferência (Técnico › Como roda, 17/12/2026; ADR-079).

- Ver: quem vê as execuções da automação.
- Mudar a ordem, habilitar e desabilitar, o modo e acrescentar: quem edita a automação (``can_edit``).
  Acrescentar uma máquina sem a automação só grava a linha; mandar a versão para ela é a Distribuição
  (a tela chama ``POST /distribuicoes`` em seguida, com as permissões de lá).
- Remover: tira da lista **e da máquina** (as versões saem do estado desejado dela). Pede também
  ``maquinas.gerenciar``. Com execução desta automação rodando nela, espera terminar.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import automacao_permite, ensure_automation_action, ensure_automation_grant, ensure_permission
from modules.access.api.dependencies import get_current_user
from modules.access.application.use_cases import PermissionChecker
from modules.access.domain.concessao import VER_EXECUCOES
from modules.access.infrastructure.adapters import build_access_adapters
from modules.dispatch.application.use_cases.queue import situacao_da_maquina, so_pelo_agent
from modules.dispatch.domain.policies import required_pool_for_execution_mode
from modules.dispatch.infrastructure.repositories.sqlalchemy_politica import (
    MAXIMO_DE_MAQUINAS,
    MODOS,
    SqlAlchemyPoliticaDeDespacho,
)
from modules.dispatch.infrastructure.repositories.sqlalchemy_queue_view import SqlAlchemyQueueReader
from modules.shared.infrastructure.avisos import CANAL_DESPACHO
from modules.telemetry.infrastructure.realtime.postgres import CANAL_FILA, notificar

log = logging.getLogger(__name__)
router = APIRouter(prefix="/automations/{automation_id}/maquinas-do-despacho", tags=["fila"])


def _agora() -> datetime:
    return datetime.now(UTC)


def _quem(user: Any) -> str | None:
    return str(getattr(user, "id", "") or "") or None


def _pode(db: Session, user: Any, *, automation_id: int | None = None, acao: str | None = None,
          permissao: str | None = None) -> bool:
    checker = PermissionChecker(build_access_adapters(db).access)
    try:
        if acao is not None:
            automacao_permite(db, user, automation_id, acao)
        if permissao is not None:
            checker.ensure_permission(user, permissao)
        return True
    except Exception:  # noqa: BLE001 - sem permissão: a tela só esconde o botão
        return False


def _automacao(db: Session, automation_id: int) -> Any:
    from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord

    automacao = db.get(CatalogAutomationRecord, automation_id)
    if automacao is None:
        raise HTTPException(status_code=404, detail="Automação não encontrada.")
    return automacao


def _versao_mais_nova(db: Session, automation_id: int) -> tuple[int | None, str]:
    """(id, modo) da versão publicada mais nova (tela, navegador ou segundo plano); sem versão: segundo plano."""
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord

    linha = db.execute(select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.manifest)
                       .where(CatalogAutomationVersionRecord.automation_id == automation_id,
                              CatalogAutomationVersionRecord.status == "published")
                       .order_by(CatalogAutomationVersionRecord.published_at.desc().nulls_last(),
                                 CatalogAutomationVersionRecord.id.desc()).limit(1)).first()
    version_id, manifesto = (linha.id, linha.manifest or {}) if linha is not None else (None, {})
    execucao = manifesto.get("execution") if isinstance(manifesto.get("execution"), dict) else {}
    return version_id, required_pool_for_execution_mode(str(execucao.get("mode") or "background"))


def _com_a_automacao(db: Session, automation_id: int) -> dict[str, str]:
    from modules.fleet.infrastructure.orm.models import DirectInstanceRecord, MachineRecord
    from modules.fleet.infrastructure.preparos import maquinas_da_automacao

    com_ela = dict(maquinas_da_automacao(db, automation_id))
    for machine_id, nome in db.execute(
            select(MachineRecord.id, MachineRecord.name)
            .join(DirectInstanceRecord, DirectInstanceRecord.machine_id == MachineRecord.id)
            .where(DirectInstanceRecord.automation_id == automation_id, DirectInstanceRecord.status == "aprovada")):
        com_ela.setdefault(machine_id, nome)
    return com_ela


def visao(db: Session, automation_id: int, user: Any) -> dict[str, Any]:
    """A lista como a fila a usa: as gravadas na ordem, depois as que têm a automação e ainda não estão nela."""
    from modules.fleet.infrastructure.orm.models import MachineRecord
    from modules.fleet.infrastructure.preparos import nomes_das_maquinas
    from modules.telemetry.api.janela import destinos_da_automacao

    automacao = _automacao(db, automation_id)
    politica = SqlAlchemyPoliticaDeDespacho(db)
    gravadas = politica.linhas(automation_id)
    com_ela = _com_a_automacao(db, automation_id)
    elegiveis = dict(db.execute(destinos_da_automacao(db, automation_id)).all())
    leitor = SqlAlchemyQueueReader(db)
    lidas = {m.id: m for m in leitor.maquinas(_agora())}
    version_id, pool = _versao_mais_nova(db, automation_id)
    # A mesma regra da fila: o Agent recusaria a versão que ainda não terminou a implantação na máquina.
    sem_a_versao = (so_pelo_agent(list(lidas.values()), automation_id, leitor.maquinas_sem_a_versao(version_id))
                    if version_id is not None else frozenset())
    ids_gravados = [g["id"] for g in gravadas]
    nomes = nomes_das_maquinas(db, [*ids_gravados, *com_ela])
    ativas = set(db.scalars(select(MachineRecord.id).where(MachineRecord.id.in_(list(nomes)), MachineRecord.status == "ativa")))

    linhas = [{**g, "salva": True} for g in gravadas if g["id"] in ativas]
    linhas += [{"id": m, "habilitada": True, "salva": False}
               for _nome, m in sorted((nome, m) for m, nome in com_ela.items() if m not in ids_gravados and m in ativas)]
    preferencial = next((linha["id"] for linha in linhas if linha["habilitada"]), None) if gravadas else None
    maquinas = []
    for posicao, linha in enumerate(linhas):
        situacao, detalhe = situacao_da_maquina(lidas.get(linha["id"]), pool, automation_id)
        if linha["id"] in sem_a_versao and situacao in ("disponivel", "ocupada"):
            situacao, detalhe = "indisponivel", "a versão mais nova ainda não está pronta nesta máquina"
        maquinas.append({
            "id": linha["id"], "nome": nomes.get(linha["id"], linha["id"]), "posicao": posicao + 1,
            "habilitada": linha["habilitada"], "salva": linha["salva"],
            "papel": ("preferencial" if linha["id"] == preferencial else "alternativa" if linha["habilitada"]
                      else "desabilitada"),
            "tem_a_automacao": linha["id"] in com_ela, "pode_executar": linha["id"] in elegiveis,
            "situacao": situacao, "detalhe": detalhe})
    listadas = {m["id"] for m in maquinas}
    candidatas = [{"id": m, "nome": nome, "tem_a_automacao": m in com_ela}
                  for m, nome in sorted(elegiveis.items(), key=lambda x: (x[1], x[0])) if m not in listadas]
    return {
        "automacao": {"id": automation_id, "nome": automacao.name,
                      "prioridade_padrao": str(getattr(automacao, "default_priority", None) or "normal")},
        "modo": politica.modo(automation_id), "configurada": bool(gravadas), "pool": pool,
        "maquinas": maquinas, "candidatas": candidatas,
        "pode_editar": _pode(db, user, automation_id=automation_id, acao="can_edit"),
        "pode_remover": _pode(db, user, automation_id=automation_id, acao="can_edit", permissao="maquinas.gerenciar"),
    }


@router.get("")
def ver(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_grant(db, user, automation_id, VER_EXECUCOES)
    return visao(db, automation_id, user)


def _auditar(db: Session, user: Any, acao: str, automation_id: int, antes: Any, depois: Any) -> None:
    from modules.governance.domain.audit import AuditEvent
    from modules.governance.infrastructure.adapters import build_governance_adapters

    build_governance_adapters(db).audit.append(AuditEvent(
        id=f"aud_{uuid4().hex}", actor_type="user", actor_id=_quem(user), action=acao,
        resource_type="automation", resource_id=str(automation_id), before=antes, after=depois, occurred_at=_agora()))


@router.put("")
def gravar(automation_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
           user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """``{"modo": "proxima"|"aguardar", "maquinas": [{"id": str, "habilitada": bool}, ...]}``: a lista inteira, na
    ordem (a primeira habilitada é a preferencial). Lista vazia apaga a ordem (volta a qualquer máquina que sirva)."""
    from modules.fleet.infrastructure.orm.models import MachineRecord

    ensure_automation_action(db, user, automation_id, "can_edit")
    _automacao(db, automation_id)
    politica = SqlAlchemyPoliticaDeDespacho(db)
    modo = corpo.get("modo", politica.modo(automation_id))
    if modo not in MODOS:
        raise HTTPException(status_code=422, detail="Escolha 'próxima disponível' ou 'aguardar a preferencial'.")
    pedidas = corpo.get("maquinas")
    if not isinstance(pedidas, list) or len(pedidas) > MAXIMO_DE_MAQUINAS or any(
            not isinstance(m, dict) or not isinstance(m.get("id"), str) or not 1 <= len(m["id"]) <= 80
            or not isinstance(m.get("habilitada", True), bool) for m in pedidas):
        raise HTTPException(status_code=422, detail=f"Mande até {MAXIMO_DE_MAQUINAS} máquinas, cada uma com o id.")
    ids = [m["id"] for m in pedidas]
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=422, detail="A mesma máquina apareceu duas vezes na lista.")
    existentes = set(db.scalars(select(MachineRecord.id).where(MachineRecord.id.in_(ids), MachineRecord.status == "ativa")))
    if faltam := [m for m in ids if m not in existentes]:
        raise HTTPException(status_code=422, detail=f"Máquina não encontrada ou desativada: {', '.join(faltam)}.")
    antes = {"modo": politica.modo(automation_id), "maquinas": politica.linhas(automation_id)}
    politica.gravar(automation_id, modo, [(m["id"], bool(m.get("habilitada", True))) for m in pedidas],
                    por=_quem(user), agora=_agora())
    _auditar(db, user, "automacao.maquinas_do_despacho_alteradas", automation_id, antes,
             {"modo": modo, "maquinas": [{"id": m["id"], "habilitada": bool(m.get("habilitada", True))} for m in pedidas]})
    db.commit()
    notificar(CANAL_FILA)
    notificar(CANAL_DESPACHO)
    return visao(db, automation_id, user)


@router.delete("/{machine_id}")
def remover(automation_id: int, machine_id: str, db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Tira a máquina da lista e a automação da máquina (as versões saem do estado desejado dela)."""
    from modules.fleet.infrastructure.preparos import retirar_automacao_da_maquina
    from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado

    ensure_automation_action(db, user, automation_id, "can_edit")
    ensure_permission(db, user, "maquinas.gerenciar")
    _automacao(db, automation_id)
    politica = SqlAlchemyPoliticaDeDespacho(db)
    if rodando := politica.rodando_na_maquina(automation_id, machine_id):
        raise HTTPException(status_code=409, detail=f"{rodando} execução(ões) desta automação rodando nesta máquina: "
                                                    "espere terminar ou pare antes de remover.")
    tirada = politica.tirar(automation_id, machine_id)
    versoes = retirar_automacao_da_maquina(db, automation_id, machine_id)
    if not tirada and not versoes:
        raise HTTPException(status_code=404, detail="A máquina não está na lista desta automação.")
    _auditar(db, user, "automacao.maquina_removida", automation_id,
             {"maquina": machine_id, "versoes": versoes}, {"maquina": None})
    db.commit()
    if versoes:
        # Depois de gravar: se o aviso falhar, a reconciliação periódica lê os vínculos persistidos.
        try:
            estado = montar_estado_desejado(db)
            estado.atualizar(machine_id)
            db.commit()
            avisar(estado.agents_avisar)
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("remover máquina da automação: erro ao avisar o Agent")
    notificar(CANAL_FILA)
    notificar(CANAL_DESPACHO)
    return visao(db, automation_id, user)
