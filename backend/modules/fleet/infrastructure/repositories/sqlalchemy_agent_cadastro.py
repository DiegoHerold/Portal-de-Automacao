"""Cadastro e identidade do Agent: pedidos, aprovação, desafio, sessão e estado (Fleet escreve)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.orm import Session

from modules.fleet.domain.identidade import (
    APROVADA,
    PEDIDO_APROVADO,
    PEDIDO_PENDENTE,
    PEDIDO_RECUSADO,
    PEDIDO_VENCIDO,
    QUARENTENA,
    REVOGADA,
)
from modules.fleet.infrastructure.orm.models import (
    AgentChallengeRecord,
    AgentConnectionRecord,
    AgentEnrollmentRequestRecord,
    AgentRecord,
    AgentSessionRecord,
    MachineRecord,
)

# Uma trava por transação para criar pedidos: os limites (por IP e pendentes) contam certo
# mesmo com pedidos ao mesmo tempo.
_TRAVA_DOS_PEDIDOS = "fleet.agent_enrollment_requests"


class SqlAlchemyAgentCadastroStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    # -- pedidos de cadastro -----------------------------------------------------------------
    def travar_pedidos(self) -> None:
        self.db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:chave))"), {"chave": _TRAVA_DOS_PEDIDOS})

    def vencer_pedidos(self, agora: datetime) -> int:
        resultado = self.db.execute(
            update(AgentEnrollmentRequestRecord)
            .where(AgentEnrollmentRequestRecord.status == PEDIDO_PENDENTE, AgentEnrollmentRequestRecord.expires_at <= agora)
            .values(status=PEDIDO_VENCIDO, decided_at=agora, motivo="vencido_sem_decisao")
        )
        return int(resultado.rowcount or 0)

    def pedido_pendente_da_chave(self, key_sha256: str) -> AgentEnrollmentRequestRecord | None:
        return self.db.scalar(select(AgentEnrollmentRequestRecord).where(
            AgentEnrollmentRequestRecord.key_sha256 == key_sha256, AgentEnrollmentRequestRecord.status == PEDIDO_PENDENTE))

    def agent_da_chave(self, key_sha256: str) -> AgentRecord | None:
        return self.db.scalar(select(AgentRecord).where(AgentRecord.key_sha256 == key_sha256))

    def pedidos_do_ip_desde(self, ip: str | None, desde: datetime) -> int:
        condicao = AgentEnrollmentRequestRecord.ip.is_(None) if ip is None else AgentEnrollmentRequestRecord.ip == ip
        return int(self.db.scalar(select(func.count(AgentEnrollmentRequestRecord.id)).where(
            condicao, AgentEnrollmentRequestRecord.created_at >= desde)) or 0)

    def pedidos_pendentes(self) -> int:
        return int(self.db.scalar(select(func.count(AgentEnrollmentRequestRecord.id)).where(
            AgentEnrollmentRequestRecord.status == PEDIDO_PENDENTE)) or 0)

    def adicionar_pedido(self, **campos: Any) -> AgentEnrollmentRequestRecord:
        pedido = AgentEnrollmentRequestRecord(**campos)
        self.db.add(pedido)
        self.db.flush()
        return pedido

    def pedido(self, pedido_id: str, *, travar: bool = False) -> AgentEnrollmentRequestRecord | None:
        consulta = select(AgentEnrollmentRequestRecord).where(AgentEnrollmentRequestRecord.id == pedido_id)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def pedido_do_agent(self, agent_id: str) -> AgentEnrollmentRequestRecord | None:
        return self.db.scalar(select(AgentEnrollmentRequestRecord).where(AgentEnrollmentRequestRecord.agent_id == agent_id))

    def listar_pedidos(self, *, todos: bool, recentes_desde: datetime) -> list[dict[str, Any]]:
        consulta = select(AgentEnrollmentRequestRecord)
        if todos:
            consulta = consulta.where(or_(
                AgentEnrollmentRequestRecord.status == PEDIDO_PENDENTE,
                and_(AgentEnrollmentRequestRecord.status.in_((PEDIDO_RECUSADO, PEDIDO_VENCIDO)),
                     AgentEnrollmentRequestRecord.decided_at >= recentes_desde)))
        else:
            consulta = consulta.where(AgentEnrollmentRequestRecord.status == PEDIDO_PENDENTE)
        pedidos = list(self.db.scalars(consulta.order_by(AgentEnrollmentRequestRecord.created_at.desc())))
        nomes_em_uso = self._nomes_em_uso()
        pendentes_por_nome: dict[str, int] = {}
        for pedido in pedidos:
            if pedido.status == PEDIDO_PENDENTE:
                chave = pedido.machine_name.strip().lower()
                pendentes_por_nome[chave] = pendentes_por_nome.get(chave, 0) + 1
        saida = []
        for pedido in pedidos:
            nome = pedido.machine_name.strip().lower()
            repetido = nome in nomes_em_uso or pendentes_por_nome.get(nome, 0) > 1
            saida.append({
                "id": pedido.id, "agent_id": pedido.agent_id, "status": pedido.status,
                "nome_maquina": pedido.machine_name, "hostname": pedido.hostname, "versao": pedido.agent_version,
                "identidade": "forte" if pedido.has_tpm else "fraca", "tpm_declarado": pedido.has_tpm,
                "codigo_conferencia": pedido.codigo_conferencia, "ip": pedido.ip, "user_agent": pedido.user_agent,
                "pedido_em": _iso(pedido.created_at), "expira_em": _iso(pedido.expires_at),
                "decidido_em": _iso(pedido.decided_at), "decidido_por": pedido.decided_by, "motivo": pedido.motivo,
                "nome_repetido": repetido,
                "maquina_anterior": self._maquina_anterior(pedido) if pedido.status == PEDIDO_PENDENTE else None,
            })
        return saida

    def _maquina_anterior(self, pedido: Any) -> dict[str, str] | None:
        """Cadastro de novo (a janela da máquina pediu outro depois de revogado ou recusado): a mesma instalação já
        esteve ligada a uma máquina por um Agent revogado. A aprovação sugere essa máquina, se ela está livre."""
        linha = self.db.execute(
            select(MachineRecord.id, MachineRecord.name)
            .join(AgentRecord, AgentRecord.machine_id == MachineRecord.id)
            .join(AgentEnrollmentRequestRecord, AgentEnrollmentRequestRecord.agent_id == AgentRecord.id)
            .where(AgentEnrollmentRequestRecord.installation_id == pedido.installation_id,
                   AgentEnrollmentRequestRecord.status == PEDIDO_APROVADO,
                   AgentEnrollmentRequestRecord.id != pedido.id,
                   AgentRecord.identity_status == REVOGADA,
                   MachineRecord.status != "removida")
            .order_by(AgentEnrollmentRequestRecord.decided_at.desc()).limit(1)).first()
        if linha is None or self.maquina_tem_agent(linha.id):
            return None
        return {"id": linha.id, "nome": linha.name}

    def _nomes_em_uso(self) -> set[str]:
        maquinas = self.db.scalars(select(MachineRecord.name).where(MachineRecord.status != "removida"))
        agents = self.db.scalars(select(AgentRecord.hostname).where(AgentRecord.identity_status.in_((APROVADA, QUARENTENA))))
        return {nome.strip().lower() for nome in [*maquinas, *agents] if nome}

    # -- aprovação -----------------------------------------------------------------------------
    def agents_cadastrados(self) -> int:
        """Os que contam no limite: aprovados e em quarentena (revogado é histórico)."""
        return int(self.db.scalar(select(func.count(AgentRecord.id)).where(
            AgentRecord.identity_status.in_((APROVADA, QUARENTENA)))) or 0)

    def maquina_tem_agent(self, machine_id: str) -> bool:
        return self.db.scalar(select(AgentRecord.id).where(
            AgentRecord.machine_id == machine_id, AgentRecord.identity_status.in_((APROVADA, QUARENTENA))).limit(1)) is not None

    def aprovar_identidade(self, agent_id: str, *, public_key: str, key_sha256: str, forca: str, por: str,
                           agora: datetime) -> None:
        self.db.execute(update(AgentRecord).where(AgentRecord.id == agent_id).values(
            public_key=public_key, key_sha256=key_sha256, identity_status=APROVADA, identity_strength=forca,
            approved_at=agora, approved_by=por, quarantined_at=None, revoked_at=None, identity_reason=None))

    def vincular_maquina(self, agent_id: str, machine_id: str) -> None:
        """O único caminho que grava ``agents.machine_id`` (o repositório geral nunca grava)."""
        self.db.execute(update(AgentRecord).where(AgentRecord.id == agent_id).values(machine_id=machine_id))

    # -- estado do Agent -----------------------------------------------------------------------
    def agent(self, agent_id: str, *, travar: bool = False) -> AgentRecord | None:
        consulta = select(AgentRecord).where(AgentRecord.id == agent_id)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def mudar_identidade(self, agent_id: str, estado: str, *, agora: datetime, motivo: str | None,
                         por: str | None = None) -> None:
        valores: dict[str, Any] = {"identity_status": estado, "identity_reason": motivo}
        if estado == QUARENTENA:
            valores["quarantined_at"] = agora
        elif estado == REVOGADA:
            valores["revoked_at"] = agora
        elif estado == APROVADA:
            valores.update(quarantined_at=None, approved_at=agora, approved_by=por)
        self.db.execute(update(AgentRecord).where(AgentRecord.id == agent_id).values(**valores))

    def apagar(self, agent_id: str, *, agora: datetime, por: str) -> None:
        self.db.execute(update(AgentRecord).where(AgentRecord.id == agent_id).values(apagado_em=agora, apagado_por=por))

    def revogar_sessoes(self, agent_id: str, agora: datetime, motivo: str) -> int:
        resultado = self.db.execute(
            update(AgentSessionRecord)
            .where(AgentSessionRecord.agent_id == agent_id, AgentSessionRecord.revoked_at.is_(None))
            .values(revoked_at=agora, motivo=motivo))
        return int(resultado.rowcount or 0)

    # -- desafio e sessão ------------------------------------------------------------------------
    def adicionar_desafio(self, **campos: Any) -> None:
        self.db.add(AgentChallengeRecord(**campos))
        self.db.flush()

    def usar_desafio(self, desafio_id: str, agent_id: str, agent_instance_id: str, agora: datetime) -> str | None:
        """Consome o desafio (uso único). Devolve o nonce; None se vencido, usado ou de outro Agent/instância."""
        linha = self.db.execute(
            update(AgentChallengeRecord)
            .where(AgentChallengeRecord.id == desafio_id, AgentChallengeRecord.agent_id == agent_id,
                   AgentChallengeRecord.agent_instance_id == agent_instance_id,
                   AgentChallengeRecord.consumed_at.is_(None), AgentChallengeRecord.expires_at > agora)
            .values(consumed_at=agora).returning(AgentChallengeRecord.nonce)
        ).first()
        return linha[0] if linha else None

    def adicionar_sessao(self, **campos: Any) -> None:
        self.db.add(AgentSessionRecord(**campos))
        self.db.flush()

    def sessao(self, token_hash: str) -> tuple[AgentSessionRecord, AgentRecord] | None:
        linha = self.db.execute(
            select(AgentSessionRecord, AgentRecord)
            .join(AgentRecord, AgentRecord.id == AgentSessionRecord.agent_id)
            .where(AgentSessionRecord.token_hash == token_hash)
        ).first()
        return (linha[0], linha[1]) if linha else None

    def sessao_por_id(self, sessao_id: str) -> AgentSessionRecord | None:
        return self.db.get(AgentSessionRecord, sessao_id)

    def sessao_valida_mais_nova(self, agent_id: str, agent_instance_id: str, agora: datetime) -> AgentSessionRecord | None:
        return self.db.scalar(
            select(AgentSessionRecord)
            .where(AgentSessionRecord.agent_id == agent_id, AgentSessionRecord.agent_instance_id == agent_instance_id,
                   AgentSessionRecord.revoked_at.is_(None), AgentSessionRecord.expires_at > agora)
            .order_by(AgentSessionRecord.expires_at.desc()).limit(1))

    def historico_de_instancias(self, agent_id: str, desde: datetime) -> list[tuple[datetime, str]]:
        """Quando cada instância apareceu: sessões abertas e conexões do WebSocket."""
        sessoes = self.db.execute(
            select(AgentSessionRecord.created_at, AgentSessionRecord.agent_instance_id)
            .where(AgentSessionRecord.agent_id == agent_id, AgentSessionRecord.created_at >= desde)).all()
        conexoes = self.db.execute(
            select(AgentConnectionRecord.connected_at, AgentConnectionRecord.agent_instance_id)
            .where(AgentConnectionRecord.agent_id == agent_id, AgentConnectionRecord.connected_at >= desde)).all()
        return [(quando, instancia) for quando, instancia in [*sessoes, *conexoes]]


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None
