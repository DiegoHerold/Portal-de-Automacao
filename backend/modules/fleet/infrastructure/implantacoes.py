"""O último relatório da implantação de cada máquina, chave e versão (Fase 4, 10/12/2026)."""

from __future__ import annotations

from dataclasses import asdict

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from modules.fleet.application.implantacoes import ImplantacaoGuardada, ServicoDeImplantacoes
from modules.fleet.infrastructure.orm.models import AgentRecord, ImplantacaoDeMaquinaRecord


def _guardada(linha: ImplantacaoDeMaquinaRecord) -> ImplantacaoGuardada:
    return ImplantacaoGuardada(linha.machine_id, linha.chave, linha.versao, linha.revisao, linha.situacao,
                               dict(linha.relatorio or {}), linha.iniciada_em, linha.atualizada_em, linha.recebido_em)


class SqlAlchemyImplantacoes:
    def __init__(self, db: Session) -> None:
        self.db = db

    def maquina_do_agent(self, agent_id: str) -> str | None:
        return self.db.scalar(select(AgentRecord.machine_id).where(AgentRecord.id == agent_id))

    def guardar(self, guardada: ImplantacaoGuardada, agent_id: str) -> bool:
        """Grava se não há relatório desta máquina, chave e versão, ou se o novo é de revisão maior (ou da mesma, com
        ``atualizada_em`` igual ou mais novo). Devolve se gravou."""
        tabela = ImplantacaoDeMaquinaRecord
        comando = insert(tabela).values(agent_id=agent_id, **asdict(guardada))
        novo = comando.excluded
        comando = comando.on_conflict_do_update(
            index_elements=[tabela.machine_id, tabela.chave, tabela.versao],
            set_={c: novo[c] for c in ("agent_id", "revisao", "situacao", "relatorio", "iniciada_em", "atualizada_em",
                                       "recebido_em")},
            where=or_(tabela.revisao < novo.revisao,
                      and_(tabela.revisao == novo.revisao, tabela.atualizada_em <= novo.atualizada_em)),
        ).returning(tabela.machine_id)
        gravou = self.db.execute(comando).first() is not None
        self.db.flush()
        return gravou

    def obter(self, machine_id: str, chave: str, versao: str) -> ImplantacaoGuardada | None:
        linha = self.db.get(ImplantacaoDeMaquinaRecord, (machine_id, chave, versao))
        return _guardada(linha) if linha is not None else None

    def da_maquina(self, machine_id: str) -> list[ImplantacaoGuardada]:
        linhas = self.db.scalars(select(ImplantacaoDeMaquinaRecord)
                                 .where(ImplantacaoDeMaquinaRecord.machine_id == machine_id)
                                 .order_by(ImplantacaoDeMaquinaRecord.atualizada_em.desc(),
                                           ImplantacaoDeMaquinaRecord.chave, ImplantacaoDeMaquinaRecord.versao))
        return [_guardada(linha) for linha in linhas]


def montar_implantacoes(db: Session) -> ServicoDeImplantacoes:
    return ServicoDeImplantacoes(SqlAlchemyImplantacoes(db))
