"""Cadastro de itens por automação e o pedido de execução a partir dele (Fase 5).

Ver a lista: ``executar`` ou ``editar_itens``. Atributos (e-mails, pastas de clientes): só
com ``editar_itens``. Mudar e importar: ``editar_itens``, sempre com auditoria.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from modules.access.api.authorization import acesso_por_automacao, ensure_automation_grant, visao_tecnica
from modules.access.api.dependencies import get_current_user
from modules.access.domain.concessao import EDITAR_ITENS, EXECUTAR
from modules.catalog.application.itens_importados import ItensComErro, gravar_itens
from modules.catalog.domain.formulario import FormularioInvalido, valores
from modules.catalog.domain.itens import ItemInvalido, configuracao_de_trabalho, conferir_grupos, previa, validar
from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord
from modules.catalog.infrastructure.repositories.sqlalchemy_itens import SqlAlchemyItemRegistry
from modules.catalog.infrastructure.cadastro_sqlite import ler_cadastro_db as ler_empresas_db
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.adapters import build_governance_adapters

router = APIRouter(prefix="/automations/{automation_id}/itens", tags=["catalog"])

LIMITE_ARQUIVO = 20 * 1024 * 1024


def _agora() -> datetime:
    return datetime.now(UTC)


def _quem(user: Any) -> str:
    return str(getattr(user, "id", "")) or "desconhecido"


def _auditar(db: Session, user: Any, acao: str, automation_id: int, chave: str, antes: Any, depois: Any) -> None:
    build_governance_adapters(db).audit.append(AuditEvent(
        id=f"aud_{uuid4().hex}", actor_type="user", actor_id=_quem(user), action=acao, resource_type="automation_item",
        resource_id=f"{automation_id}:{chave}", before=antes, after=depois, occurred_at=_agora()))


def _pode_editar(db: Session, user: Any, automation_id: int) -> bool:
    return acesso_por_automacao(db).pode(user, automation_id, EDITAR_ITENS)


def _definicao(spec: Any) -> dict[str, Any] | None:
    if spec is None:
        return None
    return {"nome": spec.label, "chave": spec.key, "grupo": spec.group_attribute,
            "atributos": spec.attributes_schema or {}, "afetam_trabalho": list(spec.work_attributes)}


@router.get("")
def listar(automation_id: int, busca: str | None = Query(default=None, max_length=120), ativos: bool | None = None,
           limite: int = Query(default=100, ge=1, le=500), pular: int = Query(default=0, ge=0),
           db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> dict[str, Any]:
    editar = _pode_editar(db, user, automation_id)
    if not editar:
        ensure_automation_grant(db, user, automation_id, EXECUTAR)
    registro = SqlAlchemyItemRegistry(db)
    itens = registro.listar(automation_id, busca=busca, ativos=ativos, limite=limite, pular=pular)
    if not editar:
        for item in itens:
            item["atributos"] = {}  # e-mails e pastas de clientes: só quem edita vê
    return {"definicao": _definicao(registro.spec(automation_id)), "pode_editar": editar,
            "contagem": registro.contar(automation_id), "itens": itens,
            "proximo": pular + limite if len(itens) == limite else None}


@router.post("", status_code=201)
def criar(automation_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
          user: Any = Depends(get_current_user)) -> dict[str, Any]:
    return _gravar(db, user, automation_id, corpo, nova=True)


@router.put("/{chave}")
def alterar(automation_id: int, chave: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
            user: Any = Depends(get_current_user)) -> dict[str, Any]:
    return _gravar(db, user, automation_id, {**corpo, "chave": chave}, nova=False)


@router.post("/{chave}/situacao")
def situacao(automation_id: int, chave: str, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> dict[str, Any]:
    ensure_automation_grant(db, user, automation_id, EDITAR_ITENS)
    registro = SqlAlchemyItemRegistry(db).obter(automation_id, chave)
    if registro is None:
        raise HTTPException(status_code=404, detail="Item não encontrado.")
    antes = registro.ativo
    registro.ativo, registro.updated_by, registro.updated_at = bool(corpo.get("ativo")), _quem(user), _agora()
    _auditar(db, user, "automacao.item.situacao", automation_id, chave, {"ativo": antes}, {"ativo": registro.ativo})
    db.commit()
    return {"chave": chave, "ativo": registro.ativo}


def _gravar(db: Session, user: Any, automation_id: int, corpo: dict[str, Any], *, nova: bool) -> dict[str, Any]:
    ensure_automation_grant(db, user, automation_id, EDITAR_ITENS)
    registro = SqlAlchemyItemRegistry(db)
    existente = registro.obter(automation_id, str(corpo.get("chave") or ""))
    if nova and existente is not None:
        raise HTTPException(status_code=409, detail="Já existe um item com essa chave.")
    if not nova and existente is None:
        raise HTTPException(status_code=404, detail="Item não encontrado.")
    form = registro.formulario(automation_id)
    if form.origem == "portal":  # colunas editadas no Portal: padrão, obrigatório e tipo (Fase 7)
        try:
            corpo = {**corpo, "atributos": valores(form.colunas, corpo.get("atributos") or {}, manter_extras=True)}
        except FormularioInvalido as exc:
            raise HTTPException(status_code=422, detail={"campos": {f"atributos.{k}": v for k, v in exc.campos.items()}}) from exc
    try:
        item = validar(registro.spec(automation_id), {**corpo, "ativo": corpo.get("ativo", existente.ativo if existente else True)})
    except ItemInvalido as exc:
        raise HTTPException(status_code=422, detail={"campos": exc.campos}) from exc
    problemas = conferir_grupos({**registro.todos(automation_id), item.chave: item})
    if item.chave in problemas:
        raise HTTPException(status_code=422, detail={"campos": {"grupo": problemas[item.chave]}})
    gravado, antes = registro.gravar(automation_id, item, por=_quem(user), agora=_agora())
    _auditar(db, user, "automacao.item.criado" if nova else "automacao.item.alterado", automation_id, item.chave, antes,
             {"rotulo": item.rotulo, "grupo": item.grupo, "atributos": item.atributos, "ativo": item.ativo})
    db.commit()
    return {"chave": gravado.chave, "rotulo": gravado.rotulo, "grupo": gravado.grupo_chave,
            "atributos": dict(gravado.atributos or {}), "ativo": gravado.ativo}


@router.post("/importar/previa")
def importar_previa(automation_id: int, arquivo: UploadFile = File(...), db: Session = Depends(get_db),
                    user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """``empresas.db`` da automação: o que seria criado e alterado, sem gravar."""
    ensure_automation_grant(db, user, automation_id, EDITAR_ITENS)
    conteudo = arquivo.file.read(LIMITE_ARQUIVO + 1)
    if len(conteudo) > LIMITE_ARQUIVO:
        raise HTTPException(status_code=413, detail="Arquivo acima de 20 MB.")
    registro = SqlAlchemyItemRegistry(db)
    spec = registro.spec(automation_id)
    try:
        vindos = ler_empresas_db(conteudo, spec)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return previa(registro.todos(automation_id), vindos, spec)


@router.post("/importar")
def importar(automation_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Grava as linhas escolhidas na prévia. Confere tudo de novo: o que vem do navegador não é confiável."""
    ensure_automation_grant(db, user, automation_id, EDITAR_ITENS)
    linhas = corpo.get("itens")
    if not isinstance(linhas, list) or not 1 <= len(linhas) <= 5000:
        raise HTTPException(status_code=422, detail="Envie de 1 a 5000 itens.")
    resultado = _aplicar(db, user, automation_id, linhas)
    db.commit()
    return resultado


def _aplicar(db: Session, user: Any, automation_id: int, linhas: list[Any]) -> dict[str, Any]:
    try:
        return gravar_itens(db, automation_id, linhas, ator_tipo="user", ator_id=_quem(user))
    except ItensComErro as exc:
        raise HTTPException(status_code=422, detail={"erros": exc.erros}) from exc


# -- tabela que a automação mandou ao conectar (Fase 8): prévia para alguém aprovar ---------------
@router.get("/proposta")
def ver_proposta(automation_id: int, db: Session = Depends(get_db),
                 user: Any = Depends(get_current_user)) -> dict[str, Any] | None:
    """Calculada de novo a cada vez: o cadastro pode ter mudado desde que a tabela chegou."""
    ensure_automation_grant(db, user, automation_id, EDITAR_ITENS)
    registro = SqlAlchemyItemRegistry(db)
    proposta = registro.proposta(automation_id)
    if proposta is None:
        return None
    return {"recebida_em": proposta.recebida_em.isoformat(), "instancia_id": proposta.instancia_id,
            "total": len(proposta.linhas),
            **previa(registro.todos(automation_id), proposta.linhas, registro.spec(automation_id))}


@router.post("/proposta/aprovar")
def aprovar_proposta(automation_id: int, corpo: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db),
                     user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Grava as linhas escolhidas (``chaves``; sem a lista, todas). A prévia sai da fila depois."""
    ensure_automation_grant(db, user, automation_id, EDITAR_ITENS)
    registro = SqlAlchemyItemRegistry(db)
    proposta = registro.proposta(automation_id)
    if proposta is None:
        raise HTTPException(status_code=404, detail="Não há tabela da automação esperando aprovação.")
    chaves = corpo.get("chaves")
    if chaves is not None and (not isinstance(chaves, list) or not all(isinstance(c, str) for c in chaves)):
        raise HTTPException(status_code=422, detail="chaves: envie uma lista de textos.")
    linhas = [l for l in proposta.linhas if isinstance(l, dict) and (chaves is None or str(l.get("chave") or "") in chaves)]
    if not linhas:
        raise HTTPException(status_code=422, detail="Nenhuma linha escolhida.")
    resultado = _aplicar(db, user, automation_id, linhas)
    registro.descartar_proposta(automation_id)
    _auditar(db, user, "automacao.itens.proposta.aprovada", automation_id, "*", {"recebida_em": proposta.recebida_em.isoformat(),
             "instancia_id": proposta.instancia_id}, {**resultado, "escolhidas": len(linhas)})
    db.commit()
    return resultado


@router.delete("/proposta", status_code=204, response_model=None)
def descartar_proposta(automation_id: int, db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> None:
    ensure_automation_grant(db, user, automation_id, EDITAR_ITENS)
    registro = SqlAlchemyItemRegistry(db)
    proposta = registro.proposta(automation_id)
    if proposta is None:
        raise HTTPException(status_code=404, detail="Não há tabela da automação esperando aprovação.")
    antes = {"recebida_em": proposta.recebida_em.isoformat(), "instancia_id": proposta.instancia_id, "resumo": proposta.resumo}
    registro.descartar_proposta(automation_id)
    _auditar(db, user, "automacao.itens.proposta.descartada", automation_id, "*", antes, None)
    db.commit()


@router.get("/destinos")
def destinos(automation_id: int, db: Session = Depends(get_db),
             user: Any = Depends(get_current_user)) -> list[dict[str, Any]]:
    """As máquinas para onde o Executar pode mandar o pedido. ``tem_a_automacao``: a automação já está ligada a ela
    (alguma versão no estado desejado da máquina, ou a instância direta aprovada); essas vêm primeiro."""
    from modules.fleet.infrastructure.orm.models import DirectInstanceRecord, MachineRecord
    from modules.fleet.infrastructure.preparos import maquinas_da_automacao
    from modules.telemetry.api.janela import destinos_da_automacao

    ensure_automation_grant(db, user, automation_id, EXECUTAR)
    if not visao_tecnica(db, user):
        return []  # ADR-082: escolher máquina é detalhe técnico; o pedido segue a ordem da automação
    consulta = destinos_da_automacao(db, automation_id).order_by(MachineRecord.name, MachineRecord.id)
    com_ela = set(maquinas_da_automacao(db, automation_id)) | set(db.scalars(select(DirectInstanceRecord.machine_id).where(
        DirectInstanceRecord.automation_id == automation_id, DirectInstanceRecord.status == "aprovada")))
    linhas = [{"id": chave, "nome": nome, "tem_a_automacao": chave in com_ela} for chave, nome in db.execute(consulta)]
    return sorted(linhas, key=lambda m: not m["tem_a_automacao"])  # estável: dentro de cada grupo, pelo nome


@router.post("/pedir-execucao", status_code=201)
def pedir_execucao(automation_id: int, corpo: dict[str, Any] = Body(...), db: Session = Depends(get_db),
                   user: Any = Depends(get_current_user)) -> dict[str, Any]:
    """Itens escolhidos do cadastro (com as filiais, se pedido) -> fila, com a versão publicada mais recente."""
    ensure_automation_grant(db, user, automation_id, EXECUTAR)
    if janela := getattr(user, "janela", None):
        # Sessão da janela da máquina (Fase 5c): só pede para a própria máquina.
        from modules.access.api.sessao_da_janela import maquina_do_agent

        if corpo.get("maquina_id") != maquina_do_agent(db, janela):
            raise HTTPException(status_code=403, detail="Pela janela, só dá para executar nesta máquina.")
    elif not visao_tecnica(db, user):
        # ADR-082: sem "Detalhes técnicos", o pedido não escolhe máquina; vale a ordem da automação.
        corpo = {k: v for k, v in corpo.items() if k not in ("maquina_id", "maquinas")}
    return pedir_execucao_da_automacao(db, automation_id, corpo, solicitante=_quem(user))


def pedir_execucao_da_automacao(db: Session, automation_id: int, corpo: dict[str, Any], *, solicitante: str,
                                origem: str = "manual") -> dict[str, Any]:
    """O pedido do Executar, sem a checagem de quem pede (a rota confere a pessoa; o webhook, o token).

    ``corpo``: ``{"chaves": [...], "com_filiais": bool, "parametros": {...}, "prioridade": int, "maquina_id": str,
    "maquinas": [str]}``. ``"todos": true`` no lugar de ``chaves``: todos os itens ativos.
    ``maquina_id`` (a janela da máquina): cada job só roda naquela máquina, que precisa poder rodar a automação.
    ``maquinas`` (17/12/2026, o Executar): as máquinas em ordem de prioridade; o job vai à primeira livre da lista
    e a nenhuma outra. Cada uma precisa poder rodar a automação e ter o que ela pede (valores e dados).
    Recusa com HTTPException 422 (``detail`` em texto ou ``{"campos": {...}}``)."""
    from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord
    from modules.dispatch.api.fila import _mudou
    from modules.dispatch.infrastructure.adapters.fila import build_fila
    from modules.orchestration.application.use_cases.queue import FilaError

    automacao = db.get(CatalogAutomationRecord, automation_id)
    if automacao is None:
        raise HTTPException(status_code=404, detail="Automação não encontrada.")
    if automacao.status == "archived" or not automacao.is_active:
        raise HTTPException(status_code=422, detail="A automação está arquivada: restaure no Catálogo para executar.")
    registro = SqlAlchemyItemRegistry(db)
    spec = registro.spec(automation_id)
    chaves = corpo.get("chaves") or []
    cadastro_inteiro = spec is not None and not spec.selectable and origem != "pendencia"
    if cadastro_inteiro and chaves:
        raise HTTPException(status_code=422, detail="Esta automação executa todos os itens ativos do cadastro; não envie chaves.")
    if (corpo.get("todos") is True or cadastro_inteiro) and spec is not None:
        # 22/12/2026: todos os itens ativos de agora (ex.: o DET, que confere todas as empresas a cada execução).
        if chaves:
            raise HTTPException(status_code=422, detail="Envie chaves ou todos, não os dois.")
        chaves = registro.chaves_ativas(automation_id)
        if not chaves:
            raise HTTPException(status_code=422, detail="Nenhum item ativo. Cadastre ou importe na aba Itens.")
    # Automação sem itens (ex.: uma conferência geral) roda sem escolher nada.
    minimo = 0 if spec is None else 1
    if not isinstance(chaves, list) or not minimo <= len(chaves) <= 2000:
        raise HTTPException(status_code=422, detail="Escolha de 1 a 2000 itens.")
    form = registro.formulario(automation_id)
    recebidos = corpo.get("parametros") or {}
    if not isinstance(recebidos, dict) or len(str(recebidos)) > 64 * 1024:
        raise HTTPException(status_code=422, detail="parametros: envie um objeto de até 64 KB.")
    if form.entrada or form.origem == "portal":
        try:  # as informações do pedido, conferidas pelos campos da automação (Fase 7)
            parametros = valores(form.entrada, recebidos)
        except FormularioInvalido as exc:
            raise HTTPException(status_code=422, detail={"campos": exc.campos}) from exc
    else:
        parametros = recebidos  # automação sem nenhum campo definido ainda: como antes da Fase 7
    escolhidos = registro.selecionar(automation_id, [str(c) for c in chaves], bool(corpo.get("com_filiais", True))) if chaves else []
    if chaves and not escolhidos:
        raise HTTPException(status_code=422, detail="Nenhum item ativo com essas chaves.")
    versao = db.scalar(select(CatalogAutomationVersionRecord.id)
                       .where(CatalogAutomationVersionRecord.automation_id == automation_id,
                              CatalogAutomationVersionRecord.status == "published")
                       .order_by(CatalogAutomationVersionRecord.id.desc()).limit(1))
    if versao is None:
        raise HTTPException(status_code=422, detail="A automação não tem versão publicada.")
    maquina = corpo.get("maquina_id")
    em_ordem = corpo.get("maquinas") or []
    if not isinstance(em_ordem, list) or len(em_ordem) > 20 or any(not isinstance(m, str) or not m for m in em_ordem) \
            or len(set(em_ordem)) != len(em_ordem):
        raise HTTPException(status_code=422, detail="maquinas: envie até 20 máquinas diferentes, em ordem de prioridade.")
    if em_ordem and maquina is not None:
        raise HTTPException(status_code=422, detail="Escolha maquina_id ou maquinas, não os dois.")
    if len(em_ordem) == 1:
        maquina, em_ordem = em_ordem[0], []
    local = corpo.get("local") is True
    if local and em_ordem:
        raise HTTPException(status_code=422, detail="Pasta local roda só na máquina dela.")
    if local and origem != "manual":
        # Webhook e pendência nunca rodam pasta local: só a pessoa, na janela da máquina.
        raise HTTPException(status_code=422, detail="Pasta local roda só pelo Rodar da janela da máquina.")
    if local:
        # Pasta local (Fase 5b): só pela janela da máquina dela; o Agent de lá só aceita com a confirmação na janela.
        from modules.telemetry.api.janela import roda_local_na_maquina

        if not isinstance(maquina, str) or not roda_local_na_maquina(db, maquina, automation_id):
            raise HTTPException(status_code=422, detail="Esta pasta local não é desta máquina, ou a máquina não executa agora.")
    elif maquina is not None or em_ordem:
        from modules.fleet.infrastructure.preparos import nomes_das_maquinas
        from modules.telemetry.api.janela import roda_na_maquina

        if maquina is not None and (not isinstance(maquina, str) or not roda_na_maquina(db, str(maquina), automation_id)):
            raise HTTPException(status_code=422, detail="Esta máquina não roda esta automação agora.")
        nomes = nomes_das_maquinas(db, em_ordem)
        fora = [nomes.get(m, m) for m in em_ordem if not roda_na_maquina(db, m, automation_id)]
        if fora:
            raise HTTPException(status_code=422, detail=f"Não roda esta automação agora: {', '.join(fora)}.")
    if not local:
        # Agent 0.5.0: sem os valores das variáveis e dos segredos obrigatórios, nem enfileira (o erro seria no meio).
        # ADR-071: nem com os dados indisponíveis (sem principal, desconectada, estrutura incompatível, transferência).
        # Com máquinas em ordem, vale para cada uma: a que pegar o job precisa ter tudo.
        from modules.catalog.infrastructure.requisitos import conferir_para_executar
        from modules.fleet.infrastructure.preparos import nomes_das_maquinas
        from modules.storage.dados.repositorio import conferir_dados_para_executar

        alvos = em_ordem or [maquina if isinstance(maquina, str) else None]
        nomes = nomes_das_maquinas(db, em_ordem) if em_ordem else {}
        for alvo in alvos:
            impedimento = conferir_para_executar(db, versao, alvo) or conferir_dados_para_executar(db, versao, alvo)
            if impedimento:
                raise HTTPException(status_code=422,
                                    detail=f"{nomes.get(alvo, alvo)}: {impedimento}" if em_ordem else impedimento)
    itens = [{"chave": r.chave, "rotulo": r.rotulo, "grupo": r.grupo_chave or r.chave, "atributos": dict(r.atributos or {}),
              "configuracao": configuracao_de_trabalho(spec, dict(r.atributos or {}))} for r in escolhidos]
    fila = build_fila(db)
    try:
        resultado = fila.enfileirar.execute(automation_version_id=versao, itens=itens,
                                            parametros=parametros,
                                            prioridade=int(corpo["prioridade"]) if corpo.get("prioridade") is not None else None,
                                            solicitante=solicitante, now=_agora(),
                                            origem="local" if local else origem, maquina=maquina, local=local,
                                            maquinas=em_ordem or None)
    except FilaError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fila.transaction.commit()
    if origem != "pendencia":
        fechar_pendencias_substituidas(db, automation_id, [i["chave"] for i in itens], resultado.get("execution_id"), solicitante)
    _mudou()
    return {**resultado, "itens": [i["chave"] for i in itens]}


def fechar_pendencias_substituidas(db: Session, automation_id: int | None, chaves: list[str], nova_execucao: str | None,
                                   por: str | None) -> None:
    """O item rodou de novo por outro caminho: a pendência dele (se houver) fecha como substituída."""
    if not automation_id or not chaves or not nova_execucao:
        return
    from modules.orchestration.pendencias.repositorio import SqlAlchemyPendencias
    from datetime import UTC, datetime as _datetime

    if SqlAlchemyPendencias(db).substituir(automation_id, [str(c) for c in chaves], nova_execucao, por, _datetime.now(UTC)):
        db.commit()
