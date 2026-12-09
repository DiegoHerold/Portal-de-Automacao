"""A janela da máquina (ADR-033, plano do Agent seção 10.1): a página compacta que o Portal Biason abre na própria
máquina, com o login do Portal. **Só aquela máquina.**

- ``GET /janela/{agent_id}``: a máquina do Agent, as automações que a pessoa vê e que esta máquina roda (com o que ela
  pode fazer em cada uma), o que roda nela agora (o mesmo do Painel), o que espera na fila para ela e as últimas
  execuções que terminaram nela (até 40, das automações que a pessoa vê). Tudo pelas
  permissões de cada automação; sem permissão nenhuma, a lista vem vazia (a página diz que a pessoa só acompanha).

Executar daqui é o mesmo pedido do Executar (``POST /automations/{id}/itens/pedir-execucao``) com ``maquina_id``: o
Portal confere as mesmas regras e prende cada job a esta máquina. Parar é a mesma rota da Fila.

Esta máquina roda a automação quando tem Agent habilitado e a versão publicada mais recente está assinada (o Agent só
roda pacote assinado), ou quando tem uma instância direta aprovada daquela automação.

Pastas locais (Fase 5b): ``locais`` traz as automações que vieram de pastas desta máquina (sem assinatura) e que a
pessoa vê; ``pode_gerenciar`` diz se ela aponta pastas (quem gerencia Máquinas).

- ``POST /janela/{agent_id}/pastas`` (``{pasta, manifesto}``): registra ou atualiza a automação da pasta (o texto do
  ``automation.yaml`` que a janela leu da pasta escolhida ali). Só quem gerencia Máquinas.
- ``DELETE /janela/{agent_id}/pastas/{automation_id}``: tira a pasta desta máquina (a automação é arquivada).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import precisa
from modules.access.api.dependencies import get_current_user
from modules.access.domain.concessao import CONTROLAR, EXECUTAR, VER_EXECUCOES, VER_TELAS_E_LOGS

router = APIRouter(tags=["janela"])

ATIVO = ("enabled", "active")
ULTIMAS = 40
TERMINADAS = ("succeeded", "partially_succeeded", "failed", "cancelled", "timed_out", "lost")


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


def _ultimas(db: Session, machine_id: str) -> list[dict[str, Any]]:
    """As execuções que terminaram nesta máquina, da mais recente (uma linha por execução)."""
    from sqlalchemy import text

    linhas = db.execute(text(
        "SELECT e.id, v.automation_id, e.status, min(a.started_at), max(coalesce(a.completed_at, e.completed_at))"
        " FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
        " JOIN orchestration_executions e ON e.id = t.execution_id JOIN automation_versions v ON v.id = t.automation_version_id"
        " WHERE a.machine_id = :m AND e.status = ANY(:fim)"
        " GROUP BY e.id, v.automation_id, e.status ORDER BY max(coalesce(a.completed_at, e.completed_at)) DESC NULLS LAST LIMIT :n"),
        {"m": machine_id, "fim": list(TERMINADAS), "n": ULTIMAS * 2}).all()
    return [{"execucao_id": e, "automation_id": int(a), "status": st, "inicio": ini.isoformat() if ini else None,
             "fim": fim.isoformat() if fim else None, "duracao_s": (fim - ini).total_seconds() if ini and fim else None}
            for e, a, st, ini, fim in linhas]


def _locais(db: Session, machine_id: str) -> list[Any]:
    from modules.catalog.infrastructure.orm.models import AutomacaoLocalRecord, CatalogAutomationRecord

    return list(db.execute(select(AutomacaoLocalRecord, CatalogAutomationRecord)
                           .join(CatalogAutomationRecord, CatalogAutomationRecord.id == AutomacaoLocalRecord.automation_id)
                           .where(AutomacaoLocalRecord.machine_id == machine_id, CatalogAutomationRecord.is_active.is_(True))
                           .order_by(CatalogAutomationRecord.name)).all())


def _gerencia_maquinas(db: Session, user: Any) -> bool:
    from modules.access.application.use_cases import PermissionChecker
    from modules.access.infrastructure.adapters import build_access_adapters

    return PermissionChecker(build_access_adapters(db).access).has_permission(user, "maquinas.gerenciar")


def versao_assinada_da_pasta(db: Session, automation_id: int) -> str | None:
    """Fase 5c: a versão de pasta assinada mais recente (publicada) desta automação local, ou ``None``."""
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord, PublicacaoRecord

    return db.scalar(select(PublicacaoRecord.versao)
                     .join(CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == PublicacaoRecord.automation_version_id)
                     .where(CatalogAutomationVersionRecord.automation_id == automation_id, PublicacaoRecord.tipo == "pasta",
                            CatalogAutomationVersionRecord.status == "published")
                     .order_by(CatalogAutomationVersionRecord.id.desc()).limit(1))


def _pode_aprovar(db: Session, user: Any, automation_id: int) -> bool:
    from modules.access.application.use_cases import PermissionChecker
    from modules.access.domain import AccessResourceNotFound, AuthorizationDenied
    from modules.access.infrastructure.adapters import build_access_adapters

    try:
        PermissionChecker(build_access_adapters(db).access).ensure_automation_action(user, automation_id, "can_approve")
        return True
    except (AuthorizationDenied, AccessResourceNotFound):
        return False


def _agent_habilitado(agente: Any) -> bool:
    return bool(agente is not None and agente.enabled and agente.administrative_status in ATIVO)


def destinos_da_automacao(db: Session, automation_id: int):
    """Máquinas elegíveis para um pedido direcionado, antes da admissão pelo Agent."""
    from modules.catalog.infrastructure.orm.models import AutomacaoLocalRecord
    from modules.fleet.infrastructure.orm.models import AgentRecord, DirectInstanceRecord, MachineRecord

    direta = select(DirectInstanceRecord.machine_id).where(
        DirectInstanceRecord.automation_id == automation_id, DirectInstanceRecord.status == "aprovada")
    elegivel = MachineRecord.id.in_(direta)
    if automation_id in _assinadas(db):
        agentes = select(AgentRecord.machine_id).where(
            AgentRecord.revoked_at.is_(None), AgentRecord.enabled.is_(True), AgentRecord.administrative_status.in_(ATIVO))
        elegivel = elegivel | MachineRecord.id.in_(agentes)
    pasta = select(AutomacaoLocalRecord.machine_id).where(AutomacaoLocalRecord.automation_id == automation_id)
    return select(MachineRecord.id, MachineRecord.name).where(
        MachineRecord.status == "ativa", elegivel, ~pasta.exists() | MachineRecord.id.in_(pasta))


def roda_na_maquina(db: Session, machine_id: str, automation_id: int) -> bool:
    from modules.fleet.infrastructure.orm.models import MachineRecord

    return db.execute(destinos_da_automacao(db, automation_id).where(MachineRecord.id == machine_id)).first() is not None


def roda_local_na_maquina(db: Session, machine_id: str, automation_id: int) -> bool:
    """Para o Rodar de uma pasta local (Fase 5b): a pasta é desta máquina, ativa, e o Agent dela está habilitado."""
    from modules.catalog.infrastructure.orm.models import AutomacaoLocalRecord
    from modules.fleet.infrastructure.orm.models import AgentRecord, MachineRecord

    maquina = db.get(MachineRecord, machine_id)
    ligada = db.get(AutomacaoLocalRecord, automation_id)
    if maquina is None or maquina.status != "ativa" or ligada is None or ligada.machine_id != machine_id:
        return False
    agentes = db.scalars(select(AgentRecord).where(AgentRecord.machine_id == machine_id, AgentRecord.revoked_at.is_(None)))
    return any(_agent_habilitado(a) for a in agentes)


@router.post("/janela/{agent_id}/leitura-local")
def leitura_local(agent_id: str, request: Request, tentativas: list[str] = Body(embed=True, max_length=100),
                  db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    from sqlalchemy import text
    from modules.access.api.sessao_da_janela import claim_da_janela
    from modules.telemetry.api.painel import _Permissoes

    if claim_da_janela(request.headers.get("authorization")) != agent_id:
        raise HTTPException(status_code=403, detail="Use a sessão da janela desta máquina.")
    agente, maquina = _maquina_do_agent(db, agent_id)
    if maquina is None or not _agent_habilitado(agente):
        raise HTTPException(status_code=403, detail="Esta máquina não está habilitada.")
    if any(not tentativa or len(tentativa) > 100 for tentativa in tentativas):
        raise HTTPException(status_code=422, detail="Identificador de tentativa inválido.")
    if not tentativas:
        return {}
    linhas = db.execute(text(
        "SELECT a.id, v.automation_id, automacao.name FROM execution_attempts a"
        " JOIN task_executions t ON t.id = a.task_execution_id"
        " JOIN automation_versions v ON v.id = t.automation_version_id"
        " JOIN automations automacao ON automacao.id = v.automation_id"
        " WHERE a.machine_id = :maquina AND a.agent_id = :agent AND a.id = ANY(:tentativas)"),
        {"maquina": maquina.id, "agent": agent_id, "tentativas": tentativas},
    ).all()
    permissoes = _Permissoes(db, user)
    return {id_: {"nome": nome, "logs": permissoes.pode(int(automacao), VER_TELAS_E_LOGS),
                  "controlar": permissoes.pode(int(automacao), CONTROLAR), "operador": str(user.id)}
            for id_, automacao, nome in linhas if permissoes.pode(int(automacao), VER_EXECUCOES)}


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
    gerencia = _gerencia_maquinas(db, user)
    locais = []
    for ligacao, automacao in _locais(db, maquina.id):
        pode = {acao: gerencia or permissoes.pode(automacao.id, acao) for acao in (VER_EXECUCOES, EXECUTAR, CONTROLAR, VER_TELAS_E_LOGS)}
        if not (pode[VER_EXECUCOES] or pode[EXECUTAR]):
            continue
        locais.append({"id": automacao.id, "nome": automacao.name, "descricao": automacao.description, "pasta": ligacao.pasta,
                       "chave_da_pasta": ligacao.chave_da_pasta, "pode_executar": pode[EXECUTAR],
                       "pode_controlar": pode[CONTROLAR], "pode_ver_telas_e_logs": pode[VER_TELAS_E_LOGS],
                       "assinada": versao_assinada_da_pasta(db, automacao.id),
                       "pode_assinar": _pode_aprovar(db, user, automacao.id)})
    agora = painel(db=db, user=user)  # o mesmo do Painel, já filtrado pelas permissões
    online = next((m["online"] for m in agora["maquinas"] if m["id"] == maquina.id), False)
    return {
        "gerado_em": agora["gerado_em"],
        "maquina": {"id": maquina.id, "nome": maquina.name, "online": online, "agent_id": agent_id,
                    "executa": _agent_habilitado(agente)},
        "automacoes": automacoes,
        "locais": locais,
        "pode_gerenciar": gerencia,
        "rodando": [e for e in agora["execucoes"] if e["maquina_id"] == maquina.id],
        "fila": [j for j in agora["aguardando"]["fila"] if j["maquina_id"] == maquina.id],
        "ultimas": [u for u in _ultimas(db, maquina.id)
                    if any(local["id"] == u["automation_id"] for local in locais) or permissoes.pode(u["automation_id"], VER_EXECUCOES)][:ULTIMAS],
    }


GRUPOS_DE_SITUACAO = {
    "concluidas": ("succeeded", "partially_succeeded"),
    "com_falha": ("failed", "timed_out", "lost"),
    "canceladas": ("cancelled",),
}


@router.get("/janela/{agent_id}/execucoes")
def historico_da_maquina(agent_id: str, situacao: str | None = None, automacao: int | None = None, dias: int = 30,
                         antes: str | None = None, limite: int = 30, db: Session = Depends(get_db),
                         user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """O histórico desta máquina (Fase 5c): as execuções que rodaram aqui, da mais recente, com o resumo do período.

    ``situacao``: ``concluidas``, ``com_falha`` ou ``canceladas``. ``antes``: o ``cursor`` da página anterior. Só as
    automações que a pessoa vê (e as pastas locais desta máquina)."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import text

    from modules.telemetry.api.painel import _Permissoes

    maquina = _maquina_ou_404(db, agent_id)
    limite = max(1, min(int(limite), 100))
    desde = datetime.now(UTC) - timedelta(days=max(1, min(int(dias), 3650)))
    permissoes = _Permissoes(db, user)
    locais = {a.id for _, a in _locais(db, maquina.id)}
    linhas = db.execute(text(
        "SELECT e.id, v.automation_id, c.name, e.status, e.origin, e.requested_by, min(a.started_at) AS inicio,"
        " max(coalesce(a.completed_at, e.completed_at)) AS fim, e.created_at,"
        " (SELECT count(*) FROM task_executions t2 WHERE t2.execution_id = e.id) AS jobs"
        " FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
        " JOIN orchestration_executions e ON e.id = t.execution_id JOIN automation_versions v ON v.id = t.automation_version_id"
        " JOIN automations c ON c.id = v.automation_id"
        " WHERE a.machine_id = :m AND e.created_at >= :desde"
        " GROUP BY e.id, v.automation_id, c.name, e.status, e.origin, e.requested_by, e.created_at"
        " ORDER BY e.created_at DESC LIMIT 2000"), {"m": maquina.id, "desde": desde}).all()
    visiveis = [r for r in linhas if r[1] in locais or permissoes.pode(int(r[1]), VER_EXECUCOES)]
    resumo = {"total": len(visiveis), **{g: sum(1 for r in visiveis if r[3] in s) for g, s in GRUPOS_DE_SITUACAO.items()},
              "rodando": sum(1 for r in visiveis if r[3] not in TERMINADAS)}
    if automacao is not None:
        visiveis = [r for r in visiveis if int(r[1]) == automacao]
    if situacao in GRUPOS_DE_SITUACAO:
        visiveis = [r for r in visiveis if r[3] in GRUPOS_DE_SITUACAO[situacao]]
    if antes:
        visiveis = [r for r in visiveis if r[8].isoformat() < antes]
    pagina = visiveis[:limite]
    return {
        "resumo": resumo,
        "execucoes": [{"execucao_id": e, "automation_id": int(a), "automacao": nome, "status": st, "origem": origem,
                       "pedida_por": quem, "inicio": ini.isoformat() if ini else None, "fim": fim.isoformat() if fim else None,
                       "duracao_s": (fim - ini).total_seconds() if ini and fim else None, "local": int(a) in locais, "jobs": jobs}
                      for e, a, nome, st, origem, quem, ini, fim, _, jobs in pagina],
        "cursor": pagina[-1][8].isoformat() if len(visiveis) > limite else None,
    }


def _maquina_ou_404(db: Session, agent_id: str) -> Any:
    _, maquina = _maquina_do_agent(db, agent_id)
    if maquina is None:
        raise HTTPException(status_code=404, detail="Esta máquina não está cadastrada no Portal.")
    return maquina


@router.post("/janela/{agent_id}/pastas", status_code=201, dependencies=[Depends(precisa("maquinas.gerenciar"))])
def registrar_pasta(agent_id: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """A pasta que a janela da máquina leu (o nome e o texto do ``automation.yaml``) vira automação local desta máquina."""
    from modules.catalog.application.dto import ActorDTO
    from modules.catalog.application.local import RegistrarPastaLocal
    from modules.catalog.domain.errors import CatalogError
    from modules.catalog.infrastructure.adapters import build_catalog_adapters

    maquina = _maquina_ou_404(db, agent_id)
    a = build_catalog_adapters(db)
    ator = ActorDTO(actor_type="user", actor_id=str(getattr(user, "id", "")) or None, actor_email=getattr(user, "email", None))
    try:
        return RegistrarPastaLocal(db, a.catalog, a.audit, a.outbox, a.transaction).execute(
            machine_id=maquina.id, nome_da_maquina=maquina.name, pasta=str(corpo.get("pasta") or ""),
            manifesto=corpo.get("manifesto"), user_id=getattr(user, "id", None), actor=ator)
    except CatalogError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _recusa_da_publicacao(exc: Any) -> Any:
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=exc.status, content={"erro": exc.mensagem, **({"codigo": exc.codigo} if exc.codigo else {}),
                                                         **({"motivo": exc.motivo} if exc.motivo else {})})


def _admin(user: Any) -> bool:
    from modules.access.domain import RoleSlug

    papel = getattr(user, "role", None)
    return getattr(papel, "slug", papel) == RoleSlug.ADMIN.value


@router.get("/janela/{agent_id}/assinatura")
def situacao_da_assinatura(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """ADR-043: a raiz, a declaração vigente (com as chaves públicas) e a próxima sequência; a janela decide se já dá
    para assinar ou se configura antes. ``pode_configurar``: só administrador cria a raiz ou declara chaves."""
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    _maquina_ou_404(db, agent_id)
    return {**montar_publicacao(db).situacao_para_a_janela(), "pode_configurar": _admin(user)}


@router.post("/janela/{agent_id}/assinatura")
def configurar_assinatura(agent_id: str, request: Request, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                          user: Any = Depends(get_current_user)) -> Any:
    """``{raiz_pem, declaracao}`` feitos na janela com a senha de assinatura deste PC: sem raiz no Portal, ela passa a
    valer (conferida com a declaração); depois, a declaração assinada por ela. Só administrador."""
    import json

    from fastapi.responses import JSONResponse

    from modules.catalog.application.publicacao import PublicacaoRecusadaNoPortal
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    if not _admin(user):
        raise HTTPException(status_code=403, detail="Só um administrador configura a assinatura.")
    _maquina_ou_404(db, agent_id)
    declaracao = corpo.get("declaracao")
    raiz_pem = corpo.get("raiz_pem")
    if not isinstance(declaracao, dict) or (raiz_pem is not None and not isinstance(raiz_pem, str)):
        raise HTTPException(status_code=422, detail="Envie a declaração de chaves assinada pela raiz.")
    try:
        resultado = montar_publicacao(db).configurar_pela_janela(
            raiz_pem, json.dumps(declaracao, ensure_ascii=False).encode("utf-8"), int(user.id),
            request.client.host if request.client else None, request.headers.get("user-agent"))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a recusa fica na auditoria
        return _recusa_da_publicacao(exc)
    return JSONResponse(status_code=201 if resultado["situacao"] == "recebida" else 200, content=resultado)


@router.post("/janela/{agent_id}/pastas/{automation_id}/assinatura/pedido", status_code=201)
def pedir_assinatura_da_pasta(agent_id: str, automation_id: int, request: Request, corpo: dict[str, Any] = Body(...),
                              db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    """Fase 5c, "Assinar esta pasta": ``{manifesto, arquivos}`` lidos pela janela → a versão de pasta e o pedido de
    assinatura (o manifesto que a janela confere e assina). Pede "aprovar" a automação, como Assinar e publicar."""
    from modules.access.api.authorization import ensure_automation_action
    from modules.catalog.application.dto import ActorDTO
    from modules.catalog.application.local import PrepararAssinaturaDaPasta
    from modules.catalog.application.publicacao import PublicacaoRecusadaNoPortal
    from modules.catalog.domain.errors import CatalogError
    from modules.catalog.infrastructure.adapters import build_catalog_adapters
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    ensure_automation_action(db, user, automation_id, "can_approve")
    maquina = _maquina_ou_404(db, agent_id)
    a = build_catalog_adapters(db)
    ator = ActorDTO(actor_type="user", actor_id=str(getattr(user, "id", "")) or None, actor_email=getattr(user, "email", None))
    try:
        return PrepararAssinaturaDaPasta(db, a.catalog, a.audit, a.outbox, a.transaction, montar_publicacao(db)).execute(
            automation_id=automation_id, machine_id=maquina.id, manifesto=corpo.get("manifesto"), arquivos=corpo.get("arquivos"),
            user_id=int(user.id), actor=ator, ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"))
    except CatalogError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PublicacaoRecusadaNoPortal as exc:
        db.rollback()
        return _recusa_da_publicacao(exc)


@router.post("/janela/{agent_id}/pastas/{automation_id}/assinatura", status_code=201)
def receber_assinatura_da_pasta(agent_id: str, automation_id: int, request: Request, corpo: dict[str, Any] = Body(...),
                                db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    """``{versao_id, envelope}``: o manifesto que a janela assinou → a cadeia inteira conferida e a versão publicada."""
    import json

    from modules.access.api.authorization import ensure_automation_action
    from modules.catalog.application.publicacao import PublicacaoRecusadaNoPortal
    from modules.catalog.infrastructure.orm.models import AutomacaoLocalRecord, CatalogAutomationVersionRecord
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    ensure_automation_action(db, user, automation_id, "can_approve")
    maquina = _maquina_ou_404(db, agent_id)
    ligacao = db.get(AutomacaoLocalRecord, automation_id)
    versao = db.get(CatalogAutomationVersionRecord, int(corpo.get("versao_id") or 0))
    if ligacao is None or ligacao.machine_id != maquina.id or versao is None or versao.automation_id != automation_id:
        raise HTTPException(status_code=404, detail="Esta pasta (ou a versão) não é desta máquina.")
    envelope = corpo.get("envelope")
    if not isinstance(envelope, dict):
        raise HTTPException(status_code=422, detail="Envie o manifesto assinado.")
    try:
        resultado = montar_publicacao(db).receber_assinatura_da_pasta(
            versao.id, json.dumps(envelope, ensure_ascii=False).encode("utf-8"), int(user.id),
            request.client.host if request.client else None, request.headers.get("user-agent"))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a recusa fica na auditoria
        return _recusa_da_publicacao(exc)
    return resultado


# -- assinar versões publicadas pelo Portal (09/12/2026, Fase 2) --------------------------------------------------------
# O que o "Publicar automação" do Portal deixa esperando assinatura (GitHub ou pasta local enviada pelo navegador): a
# janela deste PC lista, mostra o que vai assinar e assina com a chave de conteúdo e a senha. O Portal não assina.
@router.get("/janela/{agent_id}/versoes-para-assinar")
def versoes_para_assinar(agent_id: str, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    from sqlalchemy import select

    from modules.access.api.authorization import ensure_automation_action
    from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord, CatalogAutomationVersionRecord
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    _maquina_ou_404(db, agent_id)
    caso = montar_publicacao(db)
    linhas = db.execute(select(CatalogAutomationVersionRecord, CatalogAutomationRecord.name)
                        .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
                        .where(CatalogAutomationVersionRecord.package_id.is_not(None),
                               CatalogAutomationVersionRecord.status.not_in(("blocked", "deprecated")))
                        .order_by(CatalogAutomationVersionRecord.created_at.desc())).all()
    estados: dict[int, dict[str, Any]] = {}
    versoes = []
    for versao, nome in linhas:
        if versao.automation_id not in estados:
            try:
                ensure_automation_action(db, user, versao.automation_id, "can_approve")
            except HTTPException:
                estados[versao.automation_id] = {}
                continue
            estados[versao.automation_id] = caso.estado_das_versoes(versao.automation_id)["versoes"]
        estado = estados[versao.automation_id].get(str(versao.id))
        if not estado or not estado["pode_assinar"]:
            continue
        versoes.append({"versao_id": versao.id, "automation_id": versao.automation_id, "automacao": nome,
                        "versao": versao.version, "repositorio": versao.source_repository,
                        "commit": versao.source_commit_sha, "tag": versao.source_tag, "ramo": versao.source_branch,
                        "pacote_sha256": versao.artifact_sha256, "criada_em": versao.created_at.isoformat()
                        if versao.created_at else None})
    return {"pronta": caso.pronta_no_pc(), "versoes": versoes[:100]}


@router.post("/janela/{agent_id}/versoes/{version_id}/assinatura/pedido", status_code=201)
def pedir_assinatura_da_versao(agent_id: str, version_id: int, request: Request, db: Session = Depends(get_db),
                               user: Any = Depends(get_current_user)) -> Any:
    """O pedido (como "Assinar neste PC", válido por 24 h): o manifesto que a janela mostra, confere e assina."""
    from modules.access.api.authorization import ensure_automation_action
    from modules.catalog.application.publicacao import PublicacaoRecusadaNoPortal
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    _maquina_ou_404(db, agent_id)
    versao = db.get(CatalogAutomationVersionRecord, version_id)
    if versao is None:
        raise HTTPException(status_code=404, detail="Versão não encontrada.")
    ensure_automation_action(db, user, versao.automation_id, "can_approve")
    try:
        previa = montar_publicacao(db).preparar(version_id, int(user.id), request.client.host if request.client else None,
                                                request.headers.get("user-agent"), no_pc=True)
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.rollback()
        return _recusa_da_publicacao(exc)
    previa.pop("documento", None)  # a janela assina o manifesto; o documento é do caminho por arquivo
    return previa


@router.post("/janela/{agent_id}/versoes/{version_id}/assinatura", status_code=201)
def receber_assinatura_da_versao(agent_id: str, version_id: int, request: Request, corpo: dict[str, Any] = Body(...),
                                 db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> Any:
    """``{envelope}``: o manifesto assinado na janela → a cadeia conferida, o pacote conferido e a versão publicada."""
    import json

    from modules.access.api.authorization import ensure_automation_action
    from modules.catalog.application.publicacao import PublicacaoRecusadaNoPortal
    from modules.catalog.domain import publicacao as dominio
    from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    _maquina_ou_404(db, agent_id)
    versao = db.get(CatalogAutomationVersionRecord, version_id)
    if versao is None:
        raise HTTPException(status_code=404, detail="Versão não encontrada.")
    ensure_automation_action(db, user, versao.automation_id, "can_approve")
    envelope = corpo.get("envelope")
    if not isinstance(envelope, dict):
        raise HTTPException(status_code=422, detail="Envie o manifesto assinado.")
    conteudo = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
    if len(conteudo) > dominio.LIMITE_DO_ENVELOPE_NO_PC:
        raise HTTPException(status_code=413, detail="Manifesto assinado grande demais.")
    try:
        resultado = montar_publicacao(db).receber_assinatura(version_id, conteudo, int(user.id),
                                                             request.client.host if request.client else None,
                                                             request.headers.get("user-agent"))
        db.commit()
    except PublicacaoRecusadaNoPortal as exc:
        db.commit()  # a recusa fica na auditoria
        return _recusa_da_publicacao(exc)
    return resultado


@router.delete("/janela/{agent_id}/pastas/{automation_id}", status_code=204, response_model=None,
               dependencies=[Depends(precisa("maquinas.gerenciar"))])
def tirar_pasta(agent_id: str, automation_id: int, db: Session = Depends(get_db)) -> None:
    """A pasta sai desta máquina: a ligação some e a automação local é arquivada (o histórico fica)."""
    from modules.catalog.infrastructure.orm.models import AutomacaoLocalRecord, CatalogAutomationRecord

    maquina = _maquina_ou_404(db, agent_id)
    ligacao = db.get(AutomacaoLocalRecord, automation_id)
    if ligacao is None or ligacao.machine_id != maquina.id:
        raise HTTPException(status_code=404, detail="Esta pasta não está nesta máquina.")
    automacao = db.get(CatalogAutomationRecord, automation_id)
    if automacao is not None:
        automacao.status, automacao.is_active = "archived", False
    db.delete(ligacao)
    db.commit()
