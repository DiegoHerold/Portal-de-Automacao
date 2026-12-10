"""Persistência da configuração das automações (Fase 4, 10/12/2026) e a montagem do serviço com as peças reais.

O Catalog é o dono da configuração (geral e por máquina). O Fleet lê por ``configuracao_para_o_estado_desejado`` ao
montar o estado desejado de cada máquina; a configuração mudou, o Fleet manda uma revisão nova às máquinas afetadas
(``atualizar_estado_desejado``, depois do commit; a tarefa periódica pega o que falhar).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.access.infrastructure.orm.models import AccessUserRecord
from modules.catalog.domain.configuracao import campos_do_manifesto, para_a_versao
from modules.catalog.infrastructure.orm.models import (
    CatalogAutomationRecord,
    CatalogAutomationVersionRecord,
    ConfiguracaoDaAutomacaoRecord,
    ConfiguracaoDaMaquinaRecord,
)

log = logging.getLogger(__name__)


class SqlAlchemyConfiguracoes:
    def __init__(self, db: Session) -> None:
        self.db = db

    def automacao_existe(self, automation_id: int) -> bool:
        return self.db.get(CatalogAutomationRecord, automation_id) is not None

    def versao_mais_nova(self, automation_id: int) -> tuple[int, str, dict[str, Any]] | None:
        """A versão publicada mais nova: ``(id, versao, manifesto)``."""
        linha = self.db.execute(
            select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.version,
                   CatalogAutomationVersionRecord.manifest)
            .where(CatalogAutomationVersionRecord.automation_id == automation_id,
                   CatalogAutomationVersionRecord.status == "published")
            .order_by(CatalogAutomationVersionRecord.published_at.desc().nulls_last(),
                      CatalogAutomationVersionRecord.id.desc()).limit(1)).first()
        if linha is None:
            return None
        return linha.id, linha.version, dict(linha.manifest) if isinstance(linha.manifest, dict) else {}

    def geral(self, automation_id: int) -> ConfiguracaoDaAutomacaoRecord | None:
        return self.db.get(ConfiguracaoDaAutomacaoRecord, automation_id)

    def da_maquina(self, automation_id: int, machine_id: str) -> ConfiguracaoDaMaquinaRecord | None:
        return self.db.get(ConfiguracaoDaMaquinaRecord, (automation_id, machine_id))

    def das_maquinas(self, automation_id: int) -> dict[str, ConfiguracaoDaMaquinaRecord]:
        return {r.machine_id: r for r in self.db.scalars(
            select(ConfiguracaoDaMaquinaRecord).where(ConfiguracaoDaMaquinaRecord.automation_id == automation_id))}

    def gravar_geral(self, automation_id: int, valores: dict[str, Any], user_id: int | None, agora: datetime) -> None:
        registro = self.geral(automation_id) or ConfiguracaoDaAutomacaoRecord(automation_id=automation_id)
        registro.valores, registro.atualizado_em, registro.atualizado_por = valores, agora, user_id
        self.db.add(registro)
        self.db.flush()

    def gravar_da_maquina(self, automation_id: int, machine_id: str, valores: dict[str, Any], user_id: int | None,
                          agora: datetime) -> None:
        registro = (self.da_maquina(automation_id, machine_id)
                    or ConfiguracaoDaMaquinaRecord(automation_id=automation_id, machine_id=machine_id))
        registro.valores, registro.atualizado_em, registro.atualizado_por = valores, agora, user_id
        self.db.add(registro)
        self.db.flush()

    def apagar_da_maquina(self, automation_id: int, machine_id: str) -> None:
        registro = self.da_maquina(automation_id, machine_id)
        if registro is not None:
            self.db.delete(registro)
            self.db.flush()

    def nome_da_pessoa(self, user_id: int | None) -> str | None:
        if user_id is None:
            return None
        linha = self.db.execute(select(AccessUserRecord.name, AccessUserRecord.email)
                                .where(AccessUserRecord.id == user_id)).first()
        return (linha.name or linha.email) if linha is not None else None


class MaquinasDoFleet:
    """O que a configuração pergunta ao Fleet sobre as máquinas (contrato entre os contextos)."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def da_automacao(self, automation_id: int) -> dict[str, str]:
        from modules.fleet.infrastructure.preparos import maquinas_da_automacao

        return maquinas_da_automacao(self.db, automation_id)

    def nomes(self, ids: Any) -> dict[str, str]:
        from modules.fleet.infrastructure.preparos import nomes_das_maquinas

        return nomes_das_maquinas(self.db, ids)


def montar_configuracoes(db: Session) -> Any:
    from modules.catalog.application.configuracao import ServicoDeConfiguracao
    from modules.governance.infrastructure.adapters import build_governance_adapters

    return ServicoDeConfiguracao(SqlAlchemyConfiguracoes(db), MaquinasDoFleet(db),
                                 auditoria=build_governance_adapters(db).audit)


def configuracao_para_o_estado_desejado(db: Session, machine_id: str,
                                        versoes: list[tuple[int, Any]]) -> list[dict[str, Any] | None]:
    """A ``configuracao`` de cada versão (``(automation_id, manifesto)``) no estado desejado de uma máquina, na mesma
    ordem: a geral da automação com a da máquina por cima, só os campos que a versão declara; ``None`` se ela não
    declara campo (o item vai sem ``configuracao``)."""
    ids = sorted({int(automation_id) for automation_id, manifesto in versoes if campos_do_manifesto(manifesto)})
    gerais: dict[int, dict[str, Any]] = {}
    das_maquinas: dict[int, dict[str, Any]] = {}
    if ids:
        gerais = {r.automation_id: dict(r.valores or {}) for r in db.scalars(
            select(ConfiguracaoDaAutomacaoRecord).where(ConfiguracaoDaAutomacaoRecord.automation_id.in_(ids)))}
        das_maquinas = {r.automation_id: dict(r.valores or {}) for r in db.scalars(
            select(ConfiguracaoDaMaquinaRecord).where(ConfiguracaoDaMaquinaRecord.automation_id.in_(ids),
                                                      ConfiguracaoDaMaquinaRecord.machine_id == machine_id))}
    return [para_a_versao(manifesto, gerais.get(int(automation_id)), das_maquinas.get(int(automation_id)))
            for automation_id, manifesto in versoes]


def atualizar_estado_desejado(db: Session, maquinas: set[str]) -> None:
    """Depois do commit da configuração: revisão nova do estado desejado das máquinas cujo documento mudou. Falha aqui
    não derruba quem chamou: a tarefa periódica (``distribuir``) monta de novo."""
    if not maquinas:
        return
    from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado

    try:
        estado = montar_estado_desejado(db)
        alvos = estado.versoes.alvos()
        for machine_id in sorted(maquinas):
            estado.atualizar(machine_id, alvos)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("configuração: o estado desejado das máquinas não foi atualizado agora")
        return
    avisar(estado.agents_avisar)
