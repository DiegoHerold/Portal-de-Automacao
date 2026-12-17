"""Persistência dos dados das automações e a montagem do serviço com as peças reais (ADR-071).

Quem usa de fora do Storage:
- o Fleet, ao montar o estado desejado: ``dados_para_o_estado_desejado``;
- o gateway do Agent: ``receber_andamento`` (``agent.dados.andamento``) e ``andamento_da_implantacao``;
- o pedido de execução (Catalog e Dispatch): ``conferir_dados_para_executar``;
- as tarefas periódicas: ``backups_automaticos`` e ``retomar_preparacoes`` (16/12/2026).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from modules.storage.dados.aplicacao import Efeito, ServicoDeDados
from modules.storage.dados.modelos import (
    BackupDeDadosRecord,
    ConjuntoDeDadosRecord,
    MaquinaDoConjuntoRecord,
    OperacaoDeDadosRecord,
)

log = logging.getLogger(__name__)


class SqlAlchemyDados:
    def __init__(self, db: Session) -> None:
        self.db = db

    def ponto_de_retorno(self) -> Any:
        """Um savepoint: o que der errado dentro dele é desfeito sem levar o resto da transação."""
        return self.db.begin_nested()

    # -- Catalog e Fleet (leitura) ---------------------------------------------------------------------------------
    def automacao(self, automation_id: int) -> tuple[str, str] | None:
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord

        from modules.catalog.domain.publicacao import chave_da_automacao

        registro = self.db.get(CatalogAutomationRecord, automation_id)
        if registro is None or registro.apagada_em is not None:
            return None
        # A mesma chave do manifesto assinado e da oferta (key, senão o automation.id do yaml, senão o slug): é a que
        # o Agent usa no pedido e na pasta de dados.
        versao = self.versao_mais_nova(automation_id)
        return chave_da_automacao(registro.key, versao[2] if versao else None, registro.slug), registro.name

    def versao_mais_nova(self, automation_id: int) -> tuple[int, str, dict[str, Any]] | None:
        """A versão em configuração da automação (publicada ou aguardando assinatura), como no Catalog."""
        from modules.catalog.infrastructure import versao_em_configuracao
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as V

        linha = self.db.execute(versao_em_configuracao.consultar(V.id, V.version, V.manifest,
                                                                 automation_id=automation_id)).first()
        return (linha.id, linha.version, dict(linha.manifest or {})) if linha is not None else None

    def versao(self, version_id: int) -> tuple[int, str, dict[str, Any]] | None:
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as V

        linha = self.db.execute(select(V.automation_id, V.version, V.manifest).where(V.id == version_id)).first()
        return (linha.automation_id, linha.version, dict(linha.manifest or {})) if linha is not None else None

    def versao_na_maquina(self, automation_id: int, machine_id: str) -> str | None:
        """A versão publicada mais nova da automação vinculada à máquina (a que ela instala)."""
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as V
        from modules.fleet.infrastructure.orm.models import PreparoDeAutomacaoRecord as P

        return self.db.scalar(
            select(V.version).join(P, P.automation_version_id == V.id)
            .where(V.automation_id == automation_id, P.machine_id == machine_id, V.status == "published")
            .order_by(V.published_at.desc().nulls_last(), V.id.desc()).limit(1))

    def maquinas_da_automacao(self, automation_id: int) -> dict[str, str]:
        from modules.fleet.infrastructure.preparos import maquinas_da_automacao

        return maquinas_da_automacao(self.db, automation_id)

    def nomes(self, ids: set[str]) -> dict[str, str]:
        from modules.fleet.infrastructure.preparos import nomes_das_maquinas

        return nomes_das_maquinas(self.db, ids)

    def agent_da_maquina(self, machine_id: str) -> str | None:
        from modules.fleet.infrastructure.orm.models import AgentRecord

        return self.db.scalar(select(AgentRecord.id).where(
            AgentRecord.machine_id == machine_id, AgentRecord.enabled.is_(True), AgentRecord.revoked_at.is_(None),
            AgentRecord.identity_status == "aprovada").limit(1))

    def maquinas_com_agent(self) -> dict[str, str]:
        """``{id: nome}`` das máquinas ativas com Agent aprovado (as que podem ficar com os dados)."""
        from modules.fleet.infrastructure.orm.models import AgentRecord, MachineRecord

        return {i: n for i, n in self.db.execute(
            select(MachineRecord.id, MachineRecord.name).join(AgentRecord, AgentRecord.machine_id == MachineRecord.id)
            .where(MachineRecord.status == "ativa", AgentRecord.enabled.is_(True), AgentRecord.revoked_at.is_(None),
                   AgentRecord.identity_status == "aprovada"))}

    def conjuntos_com_preparacao(self, machine_id: str) -> list[ConjuntoDeDadosRecord]:
        return list(self.db.scalars(select(ConjuntoDeDadosRecord).where(
            ConjuntoDeDadosRecord.preparacao["maquina_id"].astext == machine_id).with_for_update()))

    def conjuntos_com_preparacao_pendente(self) -> list[ConjuntoDeDadosRecord]:
        """As preparações escolhidas que ainda esperam (sem recusa guardada); travadas, sem esperar quem já trava."""
        return list(self.db.scalars(select(ConjuntoDeDadosRecord).where(
            ConjuntoDeDadosRecord.preparacao.is_not(None),
            ConjuntoDeDadosRecord.preparacao["maquina_id"].astext.is_not(None),
            ConjuntoDeDadosRecord.preparacao["erro"].astext.is_(None)).with_for_update(skip_locked=True)))

    def maquina_do_agent(self, agent_id: str) -> str | None:
        from modules.fleet.infrastructure.orm.models import AgentRecord

        return self.db.scalar(select(AgentRecord.machine_id).where(AgentRecord.id == agent_id))

    def conectada(self, machine_id: str) -> bool:
        from modules.fleet.infrastructure.orm.models import AgentRecord

        return bool(self.db.scalar(select(AgentRecord.id).where(
            AgentRecord.machine_id == machine_id, AgentRecord.connectivity_status == "online",
            AgentRecord.revoked_at.is_(None)).limit(1)))

    def andamento_da_maquina(self, machine_id: str) -> dict[str, Any]:
        from modules.fleet.infrastructure.orm.models import EstadoDesejadoRecord

        estado = self.db.get(EstadoDesejadoRecord, machine_id)
        if estado is None:
            return {}
        andamento = dict(estado.andamento or {})
        # Só vale o andamento da revisão atual (a que já leva o papel novo).
        return andamento if andamento.get("revision_target") == estado.revisao else {}

    # -- conjuntos ---------------------------------------------------------------------------------------------------
    def conjunto(self, automation_id: int, *, travar: bool = False) -> ConjuntoDeDadosRecord | None:
        consulta = select(ConjuntoDeDadosRecord).where(ConjuntoDeDadosRecord.automation_id == automation_id)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def conjunto_por_id(self, conjunto_id: str, *, travar: bool = False) -> ConjuntoDeDadosRecord | None:
        consulta = select(ConjuntoDeDadosRecord).where(ConjuntoDeDadosRecord.id == conjunto_id)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def criar_conjunto(self, **campos: Any) -> ConjuntoDeDadosRecord:
        registro = ConjuntoDeDadosRecord(**campos)
        self.db.add(registro)
        self.db.flush()
        return registro

    def membros(self, conjunto_id: str) -> list[MaquinaDoConjuntoRecord]:
        return list(self.db.scalars(select(MaquinaDoConjuntoRecord)
                                    .where(MaquinaDoConjuntoRecord.conjunto_id == conjunto_id)
                                    .order_by(MaquinaDoConjuntoRecord.machine_id)))

    def membro(self, conjunto_id: str, machine_id: str | None) -> MaquinaDoConjuntoRecord | None:
        if not machine_id:
            return None
        return self.db.get(MaquinaDoConjuntoRecord, (conjunto_id, machine_id))

    def criar_membro(self, **campos: Any) -> MaquinaDoConjuntoRecord:
        registro = MaquinaDoConjuntoRecord(**campos)
        self.db.add(registro)
        self.db.flush()
        return registro

    def remover_membro(self, conjunto_id: str, machine_id: str) -> None:
        registro = self.membro(conjunto_id, machine_id)
        if registro is not None:
            self.db.delete(registro)
            self.db.flush()

    # -- operações e backups ---------------------------------------------------------------------------------------
    def operacao(self, operacao_id: str, *, travar: bool = False) -> OperacaoDeDadosRecord | None:
        consulta = select(OperacaoDeDadosRecord).where(OperacaoDeDadosRecord.id == operacao_id)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def operacoes(self, conjunto_id: str, limite: int = 30) -> list[OperacaoDeDadosRecord]:
        return list(self.db.scalars(select(OperacaoDeDadosRecord).where(OperacaoDeDadosRecord.conjunto_id == conjunto_id)
                                    .order_by(OperacaoDeDadosRecord.criada_em.desc()).limit(limite)))

    def abertas(self, conjunto_id: str) -> list[OperacaoDeDadosRecord]:
        return list(self.db.scalars(select(OperacaoDeDadosRecord).where(
            OperacaoDeDadosRecord.conjunto_id == conjunto_id,
            OperacaoDeDadosRecord.estado.in_(("em_andamento", "recuperando")))))

    def operacoes_esperando_prontidao(self, machine_id: str) -> list[OperacaoDeDadosRecord]:
        return [o for o in self.db.scalars(select(OperacaoDeDadosRecord).where(
            OperacaoDeDadosRecord.destino_machine_id == machine_id, OperacaoDeDadosRecord.tipo == "transferir_principal",
            OperacaoDeDadosRecord.estado == "em_andamento").with_for_update())
            if any(p.get("acao") == "aguardar_prontidao" and p.get("estado") in ("pendente", "em_andamento")
                   for p in o.passos or [])]

    def criar_operacao(self, **campos: Any) -> OperacaoDeDadosRecord:
        registro = OperacaoDeDadosRecord(**campos)
        self.db.add(registro)
        try:
            with self.db.begin_nested():
                self.db.flush()
        except IntegrityError as exc:
            from modules.storage.dados.dominio import DadosRecusados

            raise DadosRecusados("Já há uma operação nos dados desta automação em andamento: espere terminar.", 409,
                                 "OPERACAO_EM_ANDAMENTO") from exc
        return registro

    def backups(self, conjunto_id: str, limite: int = 50) -> list[BackupDeDadosRecord]:
        return list(self.db.scalars(select(BackupDeDadosRecord).where(BackupDeDadosRecord.conjunto_id == conjunto_id)
                                    .order_by(BackupDeDadosRecord.criado_em.desc()).limit(limite)))

    def backup(self, backup_id: str) -> BackupDeDadosRecord | None:
        return self.db.get(BackupDeDadosRecord, backup_id) if backup_id else None

    def backup_por_arquivo(self, conjunto_id: str, arquivo_id: str) -> BackupDeDadosRecord | None:
        if not arquivo_id:
            return None
        return self.db.scalar(select(BackupDeDadosRecord).where(BackupDeDadosRecord.conjunto_id == conjunto_id,
                                                                BackupDeDadosRecord.arquivo_id == arquivo_id).limit(1))

    def criar_backup(self, **campos: Any) -> BackupDeDadosRecord:
        registro = BackupDeDadosRecord(**campos)
        self.db.add(registro)
        self.db.flush()
        return registro

    def conjuntos_com_backup_vencido(self, agora: datetime) -> list[ConjuntoDeDadosRecord]:
        return list(self.db.scalars(select(ConjuntoDeDadosRecord).where(
            ConjuntoDeDadosRecord.proximo_backup_em.is_not(None), ConjuntoDeDadosRecord.proximo_backup_em <= agora)
            .with_for_update(skip_locked=True)))

    # -- comandos, auditoria ---------------------------------------------------------------------------------------
    def pedir(self, agent_id: str, payload: dict[str, Any], validade: datetime) -> str:
        from modules.fleet.infrastructure.repositories.sqlalchemy_fleet import SqlAlchemyAgentCommandRepository

        return SqlAlchemyAgentCommandRepository(self.db).create(agent_id, "agent.dados.pedido", payload, validade).id

    def auditar(self, ator: Any, acao: str, recurso: str, depois: dict[str, Any] | None = None) -> None:
        from modules.governance.domain.audit import AuditEvent
        from modules.governance.infrastructure.repositories.sqlalchemy_audit import SqlAlchemyAuditEventRepository

        ator_id = getattr(ator, "id", None)
        SqlAlchemyAuditEventRepository(self.db).append(AuditEvent(
            id=str(uuid4()), actor_type="user" if ator_id is not None else "system",
            actor_id=str(ator_id) if ator_id is not None else None, action=acao, resource_type="conjunto_de_dados",
            resource_id=recurso, after=depois or {}, occurred_at=datetime.now(UTC)))

    def novo_id(self, prefixo: str) -> str:
        return f"{prefixo}_{uuid4().hex[:24]}"

    def flush(self) -> None:
        self.db.flush()


def montar_dados(db: Session) -> ServicoDeDados:
    from modules.storage.dados.envios import montar_envios

    def cadastro(automation_id: int, conteudo: bytes, ator_id: int | None) -> dict[str, Any]:
        from modules.catalog.application.itens_importados import importar_empresas_db

        return importar_empresas_db(db, automation_id, conteudo, ator_id=ator_id)

    return ServicoDeDados(SqlAlchemyDados(db), envios=montar_envios(db), cadastro=cadastro)


def dados_para_o_estado_desejado(db: Session, machine_id: str, automacoes: list[int]) -> list[dict[str, Any] | None]:
    """O item ``dados`` de cada automação no estado desejado da máquina, na mesma ordem (``None``: sem persistência).
    Põe a máquina no conjunto se ainda não está (a primeira vira a principal)."""
    servico = montar_dados(db)
    saida: list[dict[str, Any] | None] = []
    for automation_id in automacoes:
        try:
            with db.begin_nested():
                servico.sincronizar(int(automation_id))
            saida.append(servico.para_o_estado_desejado(machine_id, int(automation_id)))
        except Exception:  # noqa: BLE001 - um conjunto com problema não derruba o estado desejado inteiro
            log.exception("dados da automação %s fora do estado desejado", automation_id)
            saida.append(None)
    return saida


def conferir_dados_para_executar(db: Session, version_id: int, machine_id: str | None = None) -> str | None:
    """``None`` se os dados permitem executar (na máquina escolhida, se houver); senão, a frase para a pessoa."""
    try:
        return montar_dados(db).bloqueio_para_executar(int(version_id), machine_id)
    except Exception:  # noqa: BLE001
        log.exception("dados: não deu para conferir a versão %s antes de executar", version_id)
        return None


def receber_andamento(db: Session, agent_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    efeito = montar_dados(db).receber_andamento(agent_id, payload)
    db.commit()
    _estado_desejado(db, efeito)
    return {"operacao_id": payload.get("operacao_id"), "estado": payload.get("estado")}


def andamento_da_implantacao(db: Session, agent_id: str) -> None:
    """Depois do ``agent.desired_state.status``: a transferência que esperava os testes de prontidão anda."""
    try:
        servico = montar_dados(db)
        machine_id = servico.repo.maquina_do_agent(agent_id)
        if machine_id is None:
            return
        efeito = servico.andamento_da_implantacao(machine_id)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("dados: o andamento da implantação não moveu as transferências agora")
        return
    _estado_desejado(db, efeito)


def backups_automaticos(db: Session) -> list[str]:
    try:
        servico = montar_dados(db)
        iniciadas = servico.backups_automaticos()
        db.commit()
        return iniciadas
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("dados: os backups automáticos não começaram agora")
        return []


def retomar_preparacoes(db: Session) -> int:
    """A tarefa periódica: começa as preparações escolhidas que nada mais segura. Devolve quantas começaram."""
    try:
        efeito, iniciadas = montar_dados(db).retomar_preparacoes()
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("dados: as preparações escolhidas não foram retomadas agora")
        return 0
    _estado_desejado(db, efeito)
    return iniciadas


def _estado_desejado(db: Session, efeito: Efeito) -> None:
    if efeito.maquinas:
        from modules.catalog.infrastructure.configuracoes import atualizar_estado_desejado

        atualizar_estado_desejado(db, set(efeito.maquinas))
