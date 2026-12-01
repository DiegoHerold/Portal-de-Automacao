"""A janela da máquina (ADR-033, plano do Agent seção 10.1): a página compacta que o Portal Biason abre na própria
máquina, com o login do Portal. **Só aquela máquina.**

- ``GET /janela/{agent_id}``: a máquina do Agent, as automações que a pessoa vê e que esta máquina roda (com o que ela
  pode fazer em cada uma), o que roda nela agora (o mesmo do Painel) e o que espera na fila para ela. Tudo pelas
  permissões de cada automação; sem permissão nenhuma, a lista vem vazia (a página diz que a pessoa só acompanha).

Executar daqui é o mesmo pedido do Executar (``POST /automations/{id}/itens/pedir-execucao``) com ``maquina_id``: o
Portal confere as mesmas regras e prende cada job a esta máquina. Parar é a mesma rota da Fila.

Esta máquina roda a automação quando tem Agent habilitado e a versão publicada mais recente está assinada (o Agent só
roda pacote assinado), ou quando tem uma instância direta aprovada daquela automação.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.dependencies import get_current_user
from modules.access.domain.concessao import CONTROLAR, EXECUTAR, VER_EXECUCOES, VER_TELAS_E_LOGS

router = APIRouter(tags=["janela"])

ATIVO = ("enabled", "active")


def _maquina_do_agent(db: Session, agent_id: str) -> Any:
    from modules.fleet.infrastructure.orm.models import AgentRecord, MachineRecord

    agente = db.get(AgentRecord, agent_id)
    if agente is None or not agente.machine_id or agente.revoked_at is not None:
        return None, None
    maquina = db.get(MachineRecord, agente.machine_id)
    return agente, maquina if maquina is not None and maquina.status != "removida" else None


def _assinadas(db: Session) -> set[int]:
    """Automações cuja versão publicada mais recente tem a publicação assinada (o Agent roda)."""
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord, PublicacaoRecord

    ultima = (select(CatalogAutomationVersionRecord.automation_id, func.max(CatalogAutomationVersionRecord.id).label("versao"))
              .where(CatalogAutomationVersionRecord.status == "published")
              .group_by(CatalogAutomationVersionRecord.automation_id).subquery())
    return set(db.scalars(select(ultima.c.automation_id)
                          .join(PublicacaoRecord, PublicacaoRecord.automation_version_id == ultima.c.versao)))


def _diretas(db: Session, machine_id: str) -> set[int]:
    from modules.fleet.infrastructure.orm.models import DirectInstanceRecord

    return set(db.scalars(select(DirectInstanceRecord.automation_id).where(
        DirectInstanceRecord.machine_id == machine_id, DirectInstanceRecord.status == "aprovada")))


def _agent_habilitado(agente: Any) -> bool:
    return bool(agente is not None and agente.enabled and agente.administrative_status in ATIVO)


def roda_na_maquina(db: Session, machine_id: str, automation_id: int) -> bool:
    """Para o Executar com ``maquina_id``: a máquina existe, está ativa e roda esta automação."""
    from modules.fleet.infrastructure.orm.models import AgentRecord, MachineRecord

    maquina = db.get(MachineRecord, machine_id)
    if maquina is None or maquina.status != "ativa":
        return False
    if automation_id in _diretas(db, machine_id):
        return True
    agentes = db.scalars(select(AgentRecord).where(AgentRecord.machine_id == machine_id, AgentRecord.revoked_at.is_(None)))
    return any(_agent_habilitado(a) for a in agentes) and automation_id in _assinadas(db)


@router.get("/janela/{agent_id}")
def janela(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    from modules.telemetry.api.painel import _Permissoes, painel
    from modules.telemetry.infrastructure.repositories.sqlalchemy_painel import SqlAlchemyPainelReader

    agente, maquina = _maquina_do_agent(db, agent_id)
    if maquina is None:
        raise HTTPException(status_code=404, detail="Esta máquina não está cadastrada no Portal.")
    permissoes = _Permissoes(db, user)
    rodam_aqui = _diretas(db, maquina.id) | (_assinadas(db) if _agent_habilitado(agente) else set())
    automacoes = []
    for a in SqlAlchemyPainelReader(db).automacoes_ativas():
        if a["id"] not in rodam_aqui:
            continue
        pode = {acao: permissoes.pode(a["id"], acao) for acao in (VER_EXECUCOES, EXECUTAR, CONTROLAR, VER_TELAS_E_LOGS)}
        if not (pode[VER_EXECUCOES] or pode[EXECUTAR]):
            continue
        automacoes.append({"id": a["id"], "nome": a["nome"], "descricao": a["descricao"], "pode_executar": pode[EXECUTAR],
                           "pode_controlar": pode[CONTROLAR], "pode_ver_telas_e_logs": pode[VER_TELAS_E_LOGS]})
    agora = painel(db=db, user=user)  # o mesmo do Painel, já filtrado pelas permissões
    online = next((m["online"] for m in agora["maquinas"] if m["id"] == maquina.id), False)
    return {
        "gerado_em": agora["gerado_em"],
        "maquina": {"id": maquina.id, "nome": maquina.name, "online": online, "agent_id": agent_id,
                    "executa": _agent_habilitado(agente)},
        "automacoes": automacoes,
        "rodando": [e for e in agora["execucoes"] if e["maquina_id"] == maquina.id],
        "fila": [j for j in agora["aguardando"]["fila"] if j["maquina_id"] == maquina.id],
    }
