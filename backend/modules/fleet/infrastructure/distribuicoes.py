"""Persistência da distribuição (Fase 3, 09/12/2026) e a montagem do serviço com as peças reais.

A fila é do Portal todo: ``travar_admissao`` (trava de transação do Postgres) deixa uma admissão por vez, e as linhas
na fila saem com ``FOR UPDATE SKIP LOCKED``. Quem chama a admissão faz isso numa transação própria, depois do commit
do que mudou (criar, andamento, conexão), para não segurar a trava junto com outras.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from modules.access.infrastructure.orm.models import AccessUserRecord
from modules.catalog.infrastructure.orm.models import (
    CatalogAutomationRecord,
    CatalogAutomationVersionRecord,
    PublicacaoRecord,
    RuntimeVersionRecord,
)
from modules.fleet.domain import distribuicao as dominio
from modules.fleet.domain.requisitos import ComponenteConhecido
from modules.fleet.infrastructure.inventarios import InventarioGuardado, SqlAlchemyInventarios
from modules.fleet.infrastructure.orm.models import (
    AgentRecord,
    DistribuicaoMaquinaRecord,
    DistribuicaoRecord,
    EstadoDesejadoRecord,
    MachineRecord,
    PreparoDeAutomacaoRecord,
)
from modules.fleet.infrastructure.preparos import MAXIMO_POR_MAQUINA, _agente_aprovado, componentes_conhecidos

# pg_advisory_xact_lock: um número fixo para "admissão da distribuição".
TRAVA_DA_ADMISSAO = 7_309_031_209


@dataclass(frozen=True)
class VersaoParaDistribuir:
    id: int
    automation_id: int
    automacao: str
    chave: str
    versao: str
    assinada: bool
    publicada: bool
    ativa: bool
    manifesto: dict[str, Any]


@dataclass(frozen=True)
class MaquinaParaDistribuir:
    id: str
    nome: str
    grupo: str | None
    ambiente: str
    tipo: str
    online: bool
    autorizada: bool


@dataclass
class Distribuicao:
    id: str
    version_id: int
    automation_id: int
    chave: str
    versao: str
    python: str | None
    criada_por: int | None
    criada_em: datetime
    cancelada_em: datetime | None = None
    cancelada_por: int | None = None


@dataclass
class Linha:
    id: str
    distribuicao_id: str
    machine_id: str
    estado: str
    classe_na_previa: str | None = None
    progresso: int | None = None
    etapa: str | None = None
    motivos: list[dict[str, Any]] = field(default_factory=list)
    erro_codigo: str | None = None
    erro: str | None = None
    historico: list[dict[str, Any]] = field(default_factory=list)
    revisao_enviada: int | None = None
    na_fila_desde: datetime | None = None
    atualizado_em: datetime | None = None
    iniciado_em: datetime | None = None
    terminado_em: datetime | None = None
    # Da distribuição (só leitura).
    version_id: int = 0
    chave: str = ""
    versao: str = ""
    python: str | None = None


_CAMPOS_DA_LINHA = ("estado", "classe_na_previa", "progresso", "etapa", "motivos", "erro_codigo", "erro", "historico",
                    "revisao_enviada", "na_fila_desde", "atualizado_em", "iniciado_em", "terminado_em")


def _distribuicao(linha: DistribuicaoRecord) -> Distribuicao:
    return Distribuicao(id=linha.id, version_id=linha.automation_version_id, automation_id=linha.automation_id,
                        chave=linha.chave, versao=linha.versao, python=linha.python, criada_por=linha.criada_por,
                        criada_em=linha.criada_em, cancelada_em=linha.cancelada_em, cancelada_por=linha.cancelada_por)


def _linha(registro: DistribuicaoMaquinaRecord, dist: DistribuicaoRecord | None = None) -> Linha:
    linha = Linha(id=registro.id, distribuicao_id=registro.distribuicao_id, machine_id=registro.machine_id,
                  estado=registro.estado, classe_na_previa=registro.classe_na_previa, progresso=registro.progresso,
                  etapa=registro.etapa, motivos=list(registro.motivos or []), erro_codigo=registro.erro_codigo, erro=registro.erro,
                  historico=list(registro.historico or []), revisao_enviada=registro.revisao_enviada,
                  na_fila_desde=registro.na_fila_desde, atualizado_em=registro.atualizado_em,
                  iniciado_em=registro.iniciado_em, terminado_em=registro.terminado_em)
    if dist is not None:
        linha.version_id, linha.chave, linha.versao, linha.python = (dist.automation_version_id, dist.chave,
                                                                     dist.versao, dist.python)
    return linha


def _online():
    return exists().where(AgentRecord.machine_id == MachineRecord.id, AgentRecord.connectivity_status == "online",
                          AgentRecord.enabled.is_(True), AgentRecord.identity_status == "aprovada",
                          AgentRecord.revoked_at.is_(None))


def _autorizada():
    return (MachineRecord.status == "ativa") & _agente_aprovado()


def _versao_ativa():
    """As mesmas condições de ``preparos._versoes_ativas`` (o que pode estar no estado desejado), sem a máquina."""
    return (select(CatalogAutomationVersionRecord.id)
            .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
            .join(PublicacaoRecord, PublicacaoRecord.automation_version_id == CatalogAutomationVersionRecord.id)
            .join(RuntimeVersionRecord, RuntimeVersionRecord.id == CatalogAutomationVersionRecord.runtime_version_id)
            .where(CatalogAutomationVersionRecord.status == "published", CatalogAutomationRecord.is_active.is_(True),
                   CatalogAutomationRecord.status != "archived", PublicacaoRecord.tipo == "automacao",
                   PublicacaoRecord.package_id.is_not(None), RuntimeVersionRecord.status == "published"))


class SqlAlchemyDistribuicoes:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.inventarios_repo = SqlAlchemyInventarios(db)

    # -- a versão --------------------------------------------------------------------------------
    def versao(self, version_id: int) -> VersaoParaDistribuir | None:
        linha = self.db.execute(
            select(CatalogAutomationVersionRecord, CatalogAutomationRecord, PublicacaoRecord)
            .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
            .outerjoin(PublicacaoRecord, PublicacaoRecord.automation_version_id == CatalogAutomationVersionRecord.id)
            .where(CatalogAutomationVersionRecord.id == version_id)).first()
        if linha is None:
            return None
        versao, automacao, publicacao = linha
        assinada = publicacao is not None and publicacao.tipo == "automacao" and publicacao.package_id is not None
        ativa = self.db.scalar(_versao_ativa().where(CatalogAutomationVersionRecord.id == version_id)) is not None
        return VersaoParaDistribuir(
            id=versao.id, automation_id=versao.automation_id, automacao=automacao.name,
            chave=publicacao.chave if publicacao is not None else str(automacao.key or ""),
            versao=publicacao.versao if publicacao is not None else versao.version, assinada=assinada,
            publicada=versao.status == "published", ativa=ativa,
            manifesto=dict(versao.manifest) if isinstance(versao.manifest, dict) else {})

    def versao_ainda_ativa(self, version_id: int) -> bool:
        return self.db.scalar(_versao_ativa().where(CatalogAutomationVersionRecord.id == version_id)) is not None

    # -- as máquinas -----------------------------------------------------------------------------
    def maquinas(self, ids: list[str] | None = None, *, so_autorizadas: bool = True) -> list[MaquinaParaDistribuir]:
        """As máquinas que podem receber a versão (ativas, com Agent aprovado e ligado), por nome. ``online``: o Agent
        está conectado agora."""
        consulta = select(MachineRecord, _online().label("online"), _autorizada().label("autorizada"))
        if so_autorizadas:
            consulta = consulta.where(_autorizada())
        if ids is not None:
            if not ids:
                return []
            consulta = consulta.where(MachineRecord.id.in_(ids))
        return [MaquinaParaDistribuir(id=m.id, nome=m.name, grupo=m.grupo, ambiente=m.ambiente or "producao", tipo=m.tipo,
                                      online=bool(online), autorizada=bool(autorizada))
                for m, online, autorizada in self.db.execute(consulta.order_by(MachineRecord.name, MachineRecord.id))]

    def maquina_do_agent(self, agent_id: str) -> str | None:
        return self.db.scalar(select(AgentRecord.machine_id).where(AgentRecord.id == agent_id))

    def inventarios(self, ids: list[str]) -> dict[str, InventarioGuardado]:
        return self.inventarios_repo.das_maquinas(ids)

    def componentes(self) -> dict[str, ComponenteConhecido]:
        return componentes_conhecidos(self.db)

    def prontas_pelo_andamento(self, ids: list[str], chave: str, versao: str) -> set[str]:
        """Máquinas cujo último andamento (da revisão vigente) conta a versão ``ok``."""
        if not ids:
            return set()
        prontas = set()
        for estado in self.db.scalars(select(EstadoDesejadoRecord).where(EstadoDesejadoRecord.machine_id.in_(ids))):
            andamento = estado.andamento or {}
            if andamento.get("revision_target") != estado.revisao:
                continue
            if any(isinstance(i, dict) and i.get("kind") == "automation" and i.get("key") == chave
                   and i.get("version") == versao and i.get("state") == "ok" for i in andamento.get("items") or []):
                prontas.add(estado.machine_id)
        return prontas

    def revisao_atual(self, machine_id: str) -> int | None:
        return self.db.scalar(select(EstadoDesejadoRecord.revisao).where(EstadoDesejadoRecord.machine_id == machine_id))

    # -- os preparos (o que entra no estado desejado) ----------------------------------------------
    def tem_preparo(self, machine_id: str, version_id: int) -> bool:
        return self.db.get(PreparoDeAutomacaoRecord, (machine_id, version_id)) is not None

    def preparos_da_maquina(self, machine_id: str) -> int:
        return int(self.db.scalar(select(func.count()).select_from(PreparoDeAutomacaoRecord)
                                  .where(PreparoDeAutomacaoRecord.machine_id == machine_id)) or 0)

    def cabe_mais_um_preparo(self, machine_id: str, version_id: int) -> bool:
        return self.tem_preparo(machine_id, version_id) or self.preparos_da_maquina(machine_id) < MAXIMO_POR_MAQUINA

    def gravar_preparo(self, machine_id: str, version_id: int, python: str | None) -> bool:
        """``True`` se o vínculo é novo."""
        resultado = self.db.execute(insert(PreparoDeAutomacaoRecord).values(
            machine_id=machine_id, automation_version_id=version_id, python=python).on_conflict_do_nothing())
        return bool(resultado.rowcount)

    # -- distribuições --------------------------------------------------------------------------
    def em_distribuicao(self, version_id: int, ids: list[str]) -> dict[str, dict[str, str]]:
        """A linha aberta (na fila ou preparando) de cada máquina numa distribuição desta versão."""
        if not ids:
            return {}
        linhas = self.db.execute(
            select(DistribuicaoMaquinaRecord.machine_id, DistribuicaoMaquinaRecord.distribuicao_id,
                   DistribuicaoMaquinaRecord.estado)
            .join(DistribuicaoRecord, DistribuicaoRecord.id == DistribuicaoMaquinaRecord.distribuicao_id)
            .where(DistribuicaoRecord.automation_version_id == version_id,
                   DistribuicaoMaquinaRecord.machine_id.in_(ids),
                   DistribuicaoMaquinaRecord.estado.in_(dominio.ABERTOS))
            .order_by(DistribuicaoRecord.criada_em)).all()
        return {m: {"distribuicao_id": d, "estado": e} for m, d, e in linhas}

    def criar(self, dist: Distribuicao, linhas: list[Linha]) -> None:
        self.db.add(DistribuicaoRecord(id=dist.id, automation_version_id=dist.version_id, automation_id=dist.automation_id,
                                       chave=dist.chave, versao=dist.versao, python=dist.python,
                                       criada_por=dist.criada_por, criada_em=dist.criada_em))
        self.db.flush()
        for linha in linhas:
            self.db.add(DistribuicaoMaquinaRecord(id=linha.id, distribuicao_id=dist.id, machine_id=linha.machine_id,
                                                  **{c: getattr(linha, c) for c in _CAMPOS_DA_LINHA}))
        self.db.flush()

    def distribuicao(self, dist_id: str, *, travar: bool = False) -> Distribuicao | None:
        linha = self.db.get(DistribuicaoRecord, dist_id, with_for_update=travar or None)
        return _distribuicao(linha) if linha is not None else None

    def cancelar(self, dist_id: str, em: datetime, por: int | None) -> None:
        linha = self.db.get(DistribuicaoRecord, dist_id, with_for_update=True)
        if linha is not None:
            linha.cancelada_em, linha.cancelada_por = em, por
            self.db.add(linha)
            self.db.flush()

    def listar(self, *, version_id: int | None = None, automation_id: int | None = None,
               limite: int = 50) -> list[tuple[Distribuicao, list[str]]]:
        consulta = select(DistribuicaoRecord)
        if version_id is not None:
            consulta = consulta.where(DistribuicaoRecord.automation_version_id == version_id)
        if automation_id is not None:
            consulta = consulta.where(DistribuicaoRecord.automation_id == automation_id)
        dists = list(self.db.scalars(consulta.order_by(DistribuicaoRecord.criada_em.desc(), DistribuicaoRecord.id.desc())
                                     .limit(limite)))
        estados: dict[str, list[str]] = {d.id: [] for d in dists}
        if dists:
            for dist_id, estado in self.db.execute(
                    select(DistribuicaoMaquinaRecord.distribuicao_id, DistribuicaoMaquinaRecord.estado)
                    .where(DistribuicaoMaquinaRecord.distribuicao_id.in_(list(estados)))):
                estados[dist_id].append(estado)
        return [(_distribuicao(d), estados[d.id]) for d in dists]

    def linhas(self, dist_id: str, *, travar: bool = False) -> list[Linha]:
        consulta = (select(DistribuicaoMaquinaRecord, MachineRecord.name)
                    .join(MachineRecord, MachineRecord.id == DistribuicaoMaquinaRecord.machine_id)
                    .where(DistribuicaoMaquinaRecord.distribuicao_id == dist_id)
                    .order_by(MachineRecord.name, DistribuicaoMaquinaRecord.id))
        if travar:
            consulta = consulta.with_for_update(of=DistribuicaoMaquinaRecord)
        dist = self.db.get(DistribuicaoRecord, dist_id)
        return [_linha(registro, dist) for registro, _ in self.db.execute(consulta)]

    def linha(self, dist_id: str, machine_id: str, *, travar: bool = False) -> Linha | None:
        consulta = select(DistribuicaoMaquinaRecord).where(DistribuicaoMaquinaRecord.distribuicao_id == dist_id,
                                                         DistribuicaoMaquinaRecord.machine_id == machine_id)
        if travar:
            consulta = consulta.with_for_update()
        registro = self.db.scalar(consulta)
        return _linha(registro, self.db.get(DistribuicaoRecord, dist_id)) if registro is not None else None

    def gravar(self, linha: Linha) -> None:
        registro = self.db.get(DistribuicaoMaquinaRecord, linha.id)
        if registro is None:
            return
        for campo in _CAMPOS_DA_LINHA:
            setattr(registro, campo, getattr(linha, campo))
        self.db.add(registro)
        self.db.flush()

    def linhas_abertas_da_maquina(self, machine_id: str) -> list[Linha]:
        """As linhas na fila ou preparando da máquina, travadas (o andamento que ela conta muda essas)."""
        consulta = (select(DistribuicaoMaquinaRecord, DistribuicaoRecord)
                    .join(DistribuicaoRecord, DistribuicaoRecord.id == DistribuicaoMaquinaRecord.distribuicao_id)
                    .where(DistribuicaoMaquinaRecord.machine_id == machine_id,
                           DistribuicaoMaquinaRecord.estado.in_(dominio.ABERTOS))
                    .order_by(DistribuicaoMaquinaRecord.id)
                    .with_for_update(of=DistribuicaoMaquinaRecord))
        return [_linha(registro, dist) for registro, dist in self.db.execute(consulta)]

    def linhas_do_relatorio(self, machine_id: str, chave: str, versao: str, revisao: int,
                            encerradas_desde: datetime) -> list[Linha]:
        """As linhas desta versão na máquina, travadas: as que estão preparando e a que acabou de terminar, enviadas até
        a revisão do relatório."""
        tabela = DistribuicaoMaquinaRecord
        consulta = (select(tabela, DistribuicaoRecord)
                    .join(DistribuicaoRecord, DistribuicaoRecord.id == tabela.distribuicao_id)
                    .where(tabela.machine_id == machine_id, DistribuicaoRecord.chave == chave,
                           DistribuicaoRecord.versao == versao, tabela.revisao_enviada <= revisao,
                           or_(tabela.estado.in_(dominio.NA_MAQUINA),
                               and_(tabela.estado.in_((dominio.PRONTA, dominio.FALHOU, dominio.NAO_ATENDE)),
                                    tabela.terminado_em >= encerradas_desde)))
                    .order_by(tabela.id)
                    .with_for_update(of=tabela))
        return [_linha(registro, dist) for registro, dist in self.db.execute(consulta)]

    def nome_da_pessoa(self, user_id: int | None) -> str | None:
        if user_id is None:
            return None
        linha = self.db.execute(select(AccessUserRecord.name, AccessUserRecord.email)
                                .where(AccessUserRecord.id == user_id)).first()
        return (linha.name or linha.email) if linha is not None else None

    # -- a admissão -----------------------------------------------------------------------------
    def limite_simultaneas(self) -> int:
        from modules.governance.infrastructure.limites import ler_limite

        return ler_limite(self.db, "distribuicao.simultaneas")

    def travar_admissao(self) -> None:
        self.db.execute(text("SELECT pg_advisory_xact_lock(:chave)"), {"chave": TRAVA_DA_ADMISSAO})

    def ha_fila(self) -> bool:
        return self.db.scalar(select(DistribuicaoMaquinaRecord.id)
                              .where(DistribuicaoMaquinaRecord.estado == dominio.NA_FILA).limit(1)) is not None

    def contar_ocupadas(self) -> int:
        """Linhas preparando de máquina com o Agent conectado: a que caiu no meio não segura a vaga (quando volta,
        continua de onde parou, mesmo que passe do limite por um tempo)."""
        return int(self.db.scalar(select(func.count()).select_from(DistribuicaoMaquinaRecord)
                                  .join(MachineRecord, MachineRecord.id == DistribuicaoMaquinaRecord.machine_id)
                                  .where(DistribuicaoMaquinaRecord.estado.in_(dominio.OCUPAM_VAGA), _online())) or 0)

    def preparando_parada(self) -> list[tuple[Linha, bool]]:
        """Linhas já na máquina (preparando, testando ou aguardando a configuração) cuja versão saiu do estado desejado
        dela: alguém tirou a máquina nos destinos da
        versão (``False``: sem vínculo) ou a versão saiu de uso (``True``: o vínculo ficou, mas a versão não vai mais).
        O Agent não vai contar mais nada delas. Linhas travadas por outra transação ficam para a próxima."""
        com_vinculo = exists().where(PreparoDeAutomacaoRecord.machine_id == DistribuicaoMaquinaRecord.machine_id,
                                     PreparoDeAutomacaoRecord.automation_version_id
                                     == DistribuicaoRecord.automation_version_id)
        ativa = DistribuicaoRecord.automation_version_id.in_(_versao_ativa())
        consulta = (select(DistribuicaoMaquinaRecord, DistribuicaoRecord, com_vinculo.label("com_vinculo"))
                    .join(DistribuicaoRecord, DistribuicaoRecord.id == DistribuicaoMaquinaRecord.distribuicao_id)
                    .where(DistribuicaoMaquinaRecord.estado.in_(dominio.NA_MAQUINA), ~com_vinculo | ~ativa)
                    .order_by(DistribuicaoMaquinaRecord.id)
                    .with_for_update(of=DistribuicaoMaquinaRecord, skip_locked=True))
        return [(_linha(registro, dist), bool(vinculo)) for registro, dist, vinculo in self.db.execute(consulta)]

    def fila(self, quantas: int) -> list[Linha]:
        """As próximas na fila (ordem de chegada), só de máquina com o Agent conectado e de distribuição não
        cancelada. Linhas travadas por outra transação ficam para a próxima admissão."""
        if quantas <= 0:
            return []
        consulta = (select(DistribuicaoMaquinaRecord, DistribuicaoRecord)
                    .join(DistribuicaoRecord, DistribuicaoRecord.id == DistribuicaoMaquinaRecord.distribuicao_id)
                    .join(MachineRecord, MachineRecord.id == DistribuicaoMaquinaRecord.machine_id)
                    .where(DistribuicaoMaquinaRecord.estado == dominio.NA_FILA, DistribuicaoRecord.cancelada_em.is_(None),
                           _autorizada(), _online())
                    .order_by(DistribuicaoMaquinaRecord.na_fila_desde, DistribuicaoMaquinaRecord.id)
                    .limit(quantas)
                    .with_for_update(of=DistribuicaoMaquinaRecord, skip_locked=True))
        return [_linha(registro, dist) for registro, dist in self.db.execute(consulta)]


class PublicacaoParaDistribuir:
    """O que a distribuição pede ao Catalog sobre a versão assinada (contrato entre os contextos)."""

    def __init__(self, db: Session) -> None:
        from modules.catalog.infrastructure.publicacao import montar_publicacao

        self._publicacao = montar_publicacao(db)

    def recusa_da_cadeia(self, version_id: int) -> str | None:
        """O código da recusa se a assinatura não passa mais na cadeia (``None``: passa)."""
        return self._publicacao.conferir_versao(version_id)

    def python_declarado(self, version_id: int) -> str | None:
        return self._publicacao.python_declarado(version_id)

    def python_publicado(self, python: str) -> bool:
        return self._publicacao.python_publicado(python)

    def conferir_para_enviar(self, version_id: int) -> tuple[str | None, str | None, str | None]:
        """Confere o pacote inteiro como no envio às máquinas. Devolve ``(python, erro, codigo)``."""
        from modules.catalog.application.publicacao import PublicacaoRecusadaNoPortal

        try:
            return self._publicacao.conferir_envio_assinado(version_id, exigir_python_publicado=False), None, None
        except PublicacaoRecusadaNoPortal as exc:
            return None, exc.mensagem, exc.codigo


def montar_distribuicoes(db: Session) -> Any:
    from modules.fleet.application.distribuicoes import ServicoDeDistribuicao
    from modules.fleet.infrastructure.versoes_do_agent import montar_estado_desejado
    from modules.governance.infrastructure.adapters import build_governance_adapters

    return ServicoDeDistribuicao(SqlAlchemyDistribuicoes(db), lambda: PublicacaoParaDistribuir(db),
                                 lambda: montar_estado_desejado(db), auditoria=build_governance_adapters(db).audit)


def admitir_na_fila(db: Session) -> int:
    """A fila da distribuição anda (numa transação própria; quem chama já fez o commit do que tinha). Falha aqui não
    derruba quem chamou: a próxima chance (andamento, conexão, a tarefa periódica) tenta de novo."""
    import logging

    from modules.fleet.infrastructure.versoes_do_agent import avisar

    try:
        servico = montar_distribuicoes(db)
        enviadas = servico.admitir()
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        logging.getLogger(__name__).exception("distribuição: a fila não andou")
        return 0
    avisar(servico.agents_avisar)
    return enviadas


def andamento_na_distribuicao(db: Session, agent_id: str, payload: dict[str, Any]) -> int:
    """``agent.desired_state.status`` depois do commit do andamento: move as linhas da máquina e, se mudou alguma,
    a fila anda."""
    import logging

    try:
        mudaram = montar_distribuicoes(db).receber_andamento(agent_id, payload)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        logging.getLogger(__name__).exception("distribuição: andamento do Agent %s não aplicado", agent_id)
        return 0
    if mudaram:
        admitir_na_fila(db)
    return mudaram


def relatorio_na_distribuicao(db: Session, agent_id: str, payload: dict[str, Any]) -> int:
    """``agent.implantacao.relatorio``: o histórico da máquina na distribuição ganha as etapas. Falha aqui não perde o
    relatório (vai num ponto de salvamento dentro da transação de quem chamou)."""
    import logging

    try:
        with db.begin_nested():
            return montar_distribuicoes(db).receber_relatorio(agent_id, payload)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("distribuição: relatório do Agent %s não entrou no histórico", agent_id)
        return 0
