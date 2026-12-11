"""Persistência dos requisitos da automação e a montagem do serviço com as peças reais (Agent 0.5.0, 10/12/2026).

O Fleet lê ``ambiente_para_o_estado_desejado`` ao montar o estado desejado; o gateway do Agent usa
``montar_requisitos(db).entregar``; o pedido de execução confere ``conferir_para_executar`` antes de enfileirar.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.catalog.infrastructure.orm.models import (
    CatalogAutomationRecord,
    CatalogAutomationVersionRecord,
    RequisitosDaAutomacaoRecord,
)


class SqlAlchemyRequisitos:
    def __init__(self, db: Session) -> None:
        self.db = db

    def automacao(self, automation_id: int) -> tuple[str, str] | None:
        registro = self.db.get(CatalogAutomationRecord, automation_id)
        if registro is None or registro.apagada_em is not None:
            return None
        return (registro.key or registro.slug), registro.name

    def versao_mais_nova(self, automation_id: int) -> tuple[int, str, dict[str, Any] | None] | None:
        linha = self.db.execute(
            select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.version,
                   CatalogAutomationVersionRecord.requisitos)
            .where(CatalogAutomationVersionRecord.automation_id == automation_id,
                   CatalogAutomationVersionRecord.status == "published")
            .order_by(CatalogAutomationVersionRecord.published_at.desc().nulls_last(),
                      CatalogAutomationVersionRecord.id.desc()).limit(1)).first()
        return (linha.id, linha.version, linha.requisitos) if linha is not None else None

    def versao_anterior(self, automation_id: int) -> tuple[int, str, dict[str, Any] | None] | None:
        """A versão publicada antes da mais nova (para mostrar só o que a nova pede de diferente)."""
        linhas = self.db.execute(
            select(CatalogAutomationVersionRecord.id, CatalogAutomationVersionRecord.version,
                   CatalogAutomationVersionRecord.requisitos)
            .where(CatalogAutomationVersionRecord.automation_id == automation_id,
                   CatalogAutomationVersionRecord.status == "published")
            .order_by(CatalogAutomationVersionRecord.published_at.desc().nulls_last(),
                      CatalogAutomationVersionRecord.id.desc()).limit(2)).all()
        return (linhas[1].id, linhas[1].version, linhas[1].requisitos) if len(linhas) > 1 else None

    def versao(self, version_id: int) -> tuple[int, str, dict[str, Any] | None] | None:
        linha = self.db.execute(
            select(CatalogAutomationVersionRecord.automation_id, CatalogAutomationVersionRecord.version,
                   CatalogAutomationVersionRecord.requisitos)
            .where(CatalogAutomationVersionRecord.id == version_id)).first()
        return (linha.automation_id, linha.version, linha.requisitos) if linha is not None else None

    def decisoes(self, automation_id: int) -> dict[str, Any]:
        registro = self.db.get(RequisitosDaAutomacaoRecord, automation_id)
        return dict(registro.decisoes or {}) if registro is not None else {}

    def gravar_decisoes(self, automation_id: int, decisoes: dict[str, Any], user_id: int | None, agora: datetime) -> None:
        registro = self.db.get(RequisitosDaAutomacaoRecord, automation_id) or RequisitosDaAutomacaoRecord(
            automation_id=automation_id)
        registro.decisoes, registro.atualizado_em, registro.atualizado_por = decisoes, agora, user_id
        self.db.add(registro)
        self.db.flush()

    def maquinas(self, automation_id: int) -> dict[str, str]:
        from modules.fleet.infrastructure.preparos import maquinas_da_automacao

        return maquinas_da_automacao(self.db, automation_id)


def cofre(db: Session) -> Any:
    from modules.governance.application.segredos import Segredos
    from modules.governance.infrastructure.adapters import build_governance_adapters
    from modules.governance.infrastructure.repositories.sqlalchemy_segredos import SqlAlchemySegredos

    adapters = build_governance_adapters(db)
    return Segredos(SqlAlchemySegredos(db), adapters.cipher, adapters.audit)


def montar_requisitos(db: Session) -> Any:
    from modules.catalog.application.requisitos import ServicoDeRequisitos

    return ServicoDeRequisitos(SqlAlchemyRequisitos(db), cofre(db))


def ambiente_para_o_estado_desejado(db: Session, machine_id: str,
                                    versoes: list[tuple[int, dict[str, Any] | None]]) -> list[dict[str, Any] | None]:
    """O ``ambiente`` de cada versão (``(automation_id, requisitos)``) no estado desejado da máquina, na mesma ordem;
    ``None`` se a versão não usa variável nem segredo."""
    if not any(isinstance(r, dict) for _, r in versoes):
        return [None] * len(versoes)
    servico = montar_requisitos(db)
    saida: list[dict[str, Any] | None] = []
    for automation_id, requisitos in versoes:
        if not isinstance(requisitos, dict):
            saida.append(None)
            continue
        try:
            saida.append(servico.para_o_estado_desejado(int(automation_id), requisitos, machine_id))
        except Exception:  # noqa: BLE001 - análise ou decisões quebradas não derrubam o estado desejado inteiro
            import logging

            logging.getLogger(__name__).exception("ambiente da automação %s fora do estado desejado", automation_id)
            saida.append(None)
    return saida


def conferir_para_executar(db: Session, version_id: int, machine_id: str | None) -> str | None:
    """``None`` se nada falta; senão a frase para a pessoa (o que preencher e onde)."""
    servico = montar_requisitos(db)
    itens = servico.faltando_para_executar(version_id, machine_id)
    if not itens:
        return None
    return (f"Faltam valores para executar: {servico.descrever(itens)}. Preencha na automação, em Requisitos "
            "(as variáveis e os segredos que ela usa).")
