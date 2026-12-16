"""Instâncias diretas: códigos de inscrição, instâncias, desafios e sessões (Fleet escreve)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, NamedTuple

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from modules.fleet.domain.maquina import DEDICADA, SIMULTANEAS_PADRAO, simultaneas_de
from modules.fleet.infrastructure.orm.models import (
    DirectChallengeRecord,
    DirectEnrollmentCodeRecord,
    DirectInstanceRecord,
    DirectSessionRecord,
    MachineRecord,
)


class CodigoReservado(NamedTuple):
    id: str
    automation_id: int
    machine_id: str | None  # escolhida ao gerar: a instância entra aprovada nela
    created_by: str | None


class SqlAlchemyDirectInstanceStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    # -- códigos -------------------------------------------------------------------------
    def adicionar_codigo(self, **campos: Any) -> None:
        self.db.add(DirectEnrollmentCodeRecord(**campos))
        self.db.flush()

    def reservar_codigo(self, code_hash: str, agora: datetime) -> CodigoReservado | None:
        """Trava o código válido (FOR UPDATE): duas inscrições com o mesmo código, só uma passa."""
        linha = self.db.execute(
            select(DirectEnrollmentCodeRecord.id, DirectEnrollmentCodeRecord.automation_id,
                   DirectEnrollmentCodeRecord.machine_id, DirectEnrollmentCodeRecord.created_by)
            .where(DirectEnrollmentCodeRecord.code_hash == code_hash, DirectEnrollmentCodeRecord.used_at.is_(None),
                   DirectEnrollmentCodeRecord.expires_at > agora)
            .with_for_update()
        ).first()
        return CodigoReservado(*linha) if linha else None

    def marcar_codigo_usado(self, codigo_id: str, instancia_id: str, agora: datetime) -> None:
        self.db.execute(update(DirectEnrollmentCodeRecord).where(DirectEnrollmentCodeRecord.id == codigo_id)
                        .values(used_at=agora, direct_instance_id=instancia_id))

    def vencer_codigos_da_automacao(self, automation_id: int, agora: datetime) -> int:
        """Os códigos ainda não usados da automação deixam de valer (a automação foi apagada)."""
        resultado: Any = self.db.execute(
            update(DirectEnrollmentCodeRecord)
            .where(DirectEnrollmentCodeRecord.automation_id == automation_id, DirectEnrollmentCodeRecord.used_at.is_(None),
                   DirectEnrollmentCodeRecord.expires_at > agora)
            .values(expires_at=agora))
        return int(resultado.rowcount or 0)

    def instancias_da_automacao(self, automation_id: int) -> list[DirectInstanceRecord]:
        return list(self.db.scalars(select(DirectInstanceRecord).where(DirectInstanceRecord.automation_id == automation_id)
                                    .order_by(DirectInstanceRecord.id)).all())

    # -- instâncias ------------------------------------------------------------------------
    def adicionar_instancia(self, **campos: Any) -> None:
        self.db.add(DirectInstanceRecord(**campos))
        self.db.flush()

    def instancia(self, instancia_id: str) -> DirectInstanceRecord | None:
        return self.db.get(DirectInstanceRecord, instancia_id)

    def registrar_declaracao(self, instancia_id: str, resumo: dict[str, Any], agora: datetime) -> None:
        instancia = self.db.get(DirectInstanceRecord, instancia_id)
        if instancia is not None:
            instancia.declarada_em, instancia.declaracao_resumo = agora, resumo
            self.db.flush()

    def registrar_verificacao(self, instancia_id: str, verificacao: dict[str, Any], agora: datetime) -> None:
        """Guarda o teste de conexão; a versão do SDK que ele traz atualiza a da inscrição (o SDK pode ter sido
        atualizado depois de inscrever)."""
        instancia = self.db.get(DirectInstanceRecord, instancia_id)
        if instancia is not None:
            instancia.verificada_em, instancia.verificacao = agora, verificacao
            if verificacao.get("versao_sdk"):
                instancia.reported_version = verificacao["versao_sdk"]
            self.db.flush()

    def da_automacao(self, automation_id: int) -> list[dict[str, Any]]:
        linhas = self.db.execute(
            select(DirectInstanceRecord, MachineRecord.name)
            .outerjoin(MachineRecord, MachineRecord.id == DirectInstanceRecord.machine_id)
            .where(DirectInstanceRecord.automation_id == automation_id)
            .order_by(DirectInstanceRecord.created_at.desc())
        ).all()
        return [{"id": i.id, "status": i.status, "nome_informado": i.reported_name, "versao": i.reported_version,
                 "inicio": i.inicio, "maquina_id": i.machine_id, "maquina_nome": nome, "inscrita_em": _iso(i.created_at),
                 "aprovada_em": _iso(i.approved_at), "aprovada_por": i.approved_by, "revogada_em": _iso(i.revoked_at),
                 "ultimo_sinal": _iso(i.last_seen_at), "declarada_em": _iso(i.declarada_em),
                 "declaracao": i.declaracao_resumo, "verificada_em": _iso(i.verificada_em),
                 "verificacao": i.verificacao} for i, nome in linhas]

    def todas(self) -> list[dict[str, Any]]:
        """Todas as instâncias (revogadas por último), com o nome da automação."""
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord

        linhas = self.db.execute(
            select(DirectInstanceRecord, MachineRecord.name, CatalogAutomationRecord.name)
            .outerjoin(MachineRecord, MachineRecord.id == DirectInstanceRecord.machine_id)
            .outerjoin(CatalogAutomationRecord, CatalogAutomationRecord.id == DirectInstanceRecord.automation_id)
            .order_by((DirectInstanceRecord.status == "revogada"), DirectInstanceRecord.created_at.desc())
        ).all()
        return [{"id": i.id, "status": i.status, "automation_id": i.automation_id, "automacao": automacao,
                 "nome_informado": i.reported_name, "versao": i.reported_version, "maquina_id": i.machine_id,
                 "maquina_nome": nome, "inscrita_em": _iso(i.created_at), "ultimo_sinal": _iso(i.last_seen_at)}
                for i, nome, automacao in linhas]

    def maquina_existe(self, machine_id: str) -> bool:
        return self.db.scalar(select(MachineRecord.id).where(MachineRecord.id == machine_id,
                                                              MachineRecord.status == "ativa")) is not None

    def revogar_sessoes(self, instancia_id: str, agora: datetime) -> None:
        self.db.execute(update(DirectSessionRecord).where(DirectSessionRecord.direct_instance_id == instancia_id,
                                                         DirectSessionRecord.revoked_at.is_(None))
                        .values(revoked_at=agora))

    # -- desafio e sessão ------------------------------------------------------------------
    def adicionar_desafio(self, **campos: Any) -> None:
        self.db.add(DirectChallengeRecord(**campos))
        self.db.flush()

    def usar_desafio(self, desafio_id: str, instancia_id: str, agora: datetime) -> str | None:
        """Consome o desafio (uso único). Devolve o nonce, ou None se vencido, usado ou de outra."""
        linha = self.db.execute(
            update(DirectChallengeRecord)
            .where(DirectChallengeRecord.id == desafio_id, DirectChallengeRecord.direct_instance_id == instancia_id,
                   DirectChallengeRecord.used_at.is_(None), DirectChallengeRecord.expires_at > agora)
            .values(used_at=agora).returning(DirectChallengeRecord.nonce)
        ).first()
        return linha[0] if linha else None

    def adicionar_sessao(self, **campos: Any) -> None:
        self.db.add(DirectSessionRecord(**campos))
        self.db.flush()

    def sessao(self, token_hash: str) -> tuple[DirectSessionRecord, DirectInstanceRecord] | None:
        linha = self.db.execute(
            select(DirectSessionRecord, DirectInstanceRecord)
            .join(DirectInstanceRecord, DirectInstanceRecord.id == DirectSessionRecord.direct_instance_id)
            .where(DirectSessionRecord.token_hash == token_hash)
        ).first()
        return (linha[0], linha[1]) if linha else None


class SqlAlchemyMachineStore:
    """Cadastro de máquinas pelo administrador (com ou sem Agent, ADR-019)."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def listar(self) -> list[dict[str, Any]]:
        """As máquinas do cadastro, com o tipo e o Agent ligado (aprovado ou em quarentena; o revogado
        só aparece se não houver outro). A apagada não aparece mais (fica só no histórico)."""
        maquinas = list(self.db.scalars(select(MachineRecord).where(MachineRecord.status != "removida")
                                        .order_by(MachineRecord.name)))
        agents = self._agents_das_maquinas([m.id for m in maquinas])
        return [{"id": m.id, "nome": m.name, "status": m.status, "capacidade": m.pool_capacity, "tipo": m.tipo,
                 "horario_da_pessoa": m.horario_da_pessoa, "simultaneas_segundo_plano": simultaneas_de(m.pool_capacity),
                 "anel": m.anel, "grupo": m.grupo, "ambiente": m.ambiente, "agent": agents.get(m.id)} for m in maquinas]

    def _agents_das_maquinas(self, ids: list[str]) -> dict[str, dict[str, Any]]:
        from modules.fleet.infrastructure.orm.models import AgentRecord

        if not ids:
            return {}
        ordem = {"aprovada": 0, "quarentena": 1, "revogada": 2}
        escolhido: dict[str, AgentRecord] = {}
        for agente in self.db.scalars(select(AgentRecord).where(AgentRecord.machine_id.in_(ids), AgentRecord.apagado_em.is_(None))):
            atual = escolhido.get(agente.machine_id)
            chave = (ordem.get(agente.identity_status, 3), -(agente.approved_at or agente.created_at).timestamp())
            if atual is None or chave < (ordem.get(atual.identity_status, 3), -(atual.approved_at or atual.created_at).timestamp()):
                escolhido[agente.machine_id] = agente
        return {machine_id: {"id": a.id, "nome": a.name, "hostname": a.hostname, "identidade": a.identity_status,
                             "forca": a.identity_strength, "conectividade": a.connectivity_status,
                             "situacao": a.administrative_status, "versao": a.current_version,
                             "ultimo_sinal": _iso(a.last_seen_at)}
                for machine_id, a in escolhido.items()}

    def nome_em_uso(self, nome: str) -> bool:
        """Inativa também segura o nome (o índice do banco só libera o das apagadas)."""
        return self.db.scalar(select(MachineRecord.id).where(MachineRecord.name == nome,
                                                              MachineRecord.status != "removida")) is not None

    def adicionar(self, *, machine_id: str, nome: str, campos: dict[str, Any] | None = None) -> MachineRecord:
        maquina = MachineRecord(id=machine_id, name=nome, tipo=DEDICADA, anel="estavel", ambiente="producao")
        self.db.add(maquina)
        self.ajustar(maquina, campos or {})
        self.db.flush()
        return maquina

    def ativa_para_alterar(self, machine_id: str) -> MachineRecord | None:
        """Só máquina ativa recebe um Agent novo; trava a linha até o fim da aprovação."""
        return self.db.scalar(select(MachineRecord).where(
            MachineRecord.id == machine_id, MachineRecord.status == "ativa").with_for_update())

    def ajustar(self, maquina: MachineRecord, campos: dict[str, Any]) -> None:
        """Grava os campos já conferidos por ``domain.maquina.campos_da_maquina``."""
        if "nome" in campos:
            maquina.name = campos["nome"]
        if "tipo" in campos:
            maquina.tipo = campos["tipo"]
        if "horario_da_pessoa" in campos:
            maquina.horario_da_pessoa = campos["horario_da_pessoa"]
        if "simultaneas_segundo_plano" in campos:
            capacidade = dict(maquina.pool_capacity or {"interactive": 1, "browser": 1, "background": SIMULTANEAS_PADRAO})
            capacidade["background"] = campos["simultaneas_segundo_plano"]
            maquina.pool_capacity = capacidade
        if "grupo" in campos:
            maquina.grupo = campos["grupo"]
        if "ambiente" in campos:
            maquina.ambiente = campos["ambiente"]
        self.db.flush()

    @staticmethod
    def descrever(maquina: MachineRecord) -> dict[str, Any]:
        return {"id": maquina.id, "nome": maquina.name, "status": maquina.status, "tipo": maquina.tipo,
                "horario_da_pessoa": maquina.horario_da_pessoa,
                "simultaneas_segundo_plano": simultaneas_de(maquina.pool_capacity), "capacidade": maquina.pool_capacity,
                "anel": maquina.anel, "grupo": maquina.grupo, "ambiente": maquina.ambiente or "producao"}

    # -- apagar uma máquina do cadastro ---------------------------------------------------------
    def obter(self, machine_id: str) -> MachineRecord | None:
        maquina = self.db.get(MachineRecord, machine_id)
        return None if maquina is None or maquina.status == "removida" else maquina

    def instancias_na_maquina(self, machine_id: str) -> list[dict[str, Any]]:
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord

        linhas = self.db.execute(
            select(DirectInstanceRecord, CatalogAutomationRecord.name)
            .outerjoin(CatalogAutomationRecord, CatalogAutomationRecord.id == DirectInstanceRecord.automation_id)
            .where(DirectInstanceRecord.machine_id == machine_id, DirectInstanceRecord.status != "revogada")
            .order_by(CatalogAutomationRecord.name)).all()
        return [{"instancia_id": i.id, "automation_id": i.automation_id, "automacao": nome, "situacao": i.status}
                for i, nome in linhas]

    def agents_na_maquina(self, machine_id: str) -> list[dict[str, Any]]:
        from modules.fleet.infrastructure.orm.models import AgentRecord

        return [{"id": a.id, "nome": a.name}
                for a in self.db.scalars(select(AgentRecord).where(AgentRecord.machine_id == machine_id,
                                                                   AgentRecord.identity_status != "revogada"))]

    def desvincular(self, machine_id: str) -> None:
        """Instância aprovada ou em quarentena volta a pendente (sem máquina); a pendente perde a máquina.
        A revogada continua com ela, como histórico: o banco exige máquina em toda instância que não está
        pendente (``ck_direct_instances_machine_after_approval``), e a máquina apagada fica no cadastro, marcada.
        Agent fica sem máquina. Ninguém recebe trabalho por uma máquina apagada."""
        from modules.fleet.infrastructure.orm.models import AgentRecord

        self.db.execute(update(DirectInstanceRecord).where(
            DirectInstanceRecord.machine_id == machine_id, DirectInstanceRecord.status.in_(("aprovada", "quarentena")),
        ).values(machine_id=None, status="pendente", approved_at=None, approved_by=None, quarantined_at=None))
        self.db.execute(update(DirectInstanceRecord).where(DirectInstanceRecord.machine_id == machine_id,
                                                           DirectInstanceRecord.status == "pendente")
                        .values(machine_id=None))
        self.db.execute(update(AgentRecord).where(AgentRecord.machine_id == machine_id).values(machine_id=None))
        self.db.flush()

    def marcar_removida(self, machine_id: str, agora: datetime) -> None:
        maquina = self.db.get(MachineRecord, machine_id)
        maquina.status, maquina.removida_em = "removida", agora
        self.db.flush()


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None
