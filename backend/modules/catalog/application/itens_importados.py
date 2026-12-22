"""Gravar no cadastro de itens o que veio de uma importação (Catalog é o dono dos itens).

Usado pela aba Itens (``POST /automations/{id}/itens/importar``) e pelo módulo de dados (ADR-076): restaurado na
máquina um dump enviado pela tela, as empresas do ``empresas.db`` dele entram no cadastro do Portal, para escolher no
Executar sem outro passo. Grava novos e alterados; nunca apaga item.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from modules.catalog.domain.itens import previa, validar
from modules.catalog.infrastructure.repositories.sqlalchemy_itens import SqlAlchemyItemRegistry
from modules.catalog.infrastructure.cadastro_sqlite import ler_cadastro_db as ler_empresas_db
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.adapters import build_governance_adapters


class ItensComErro(ValueError):
    def __init__(self, erros: list[dict[str, Any]]) -> None:
        super().__init__(f"{len(erros)} linha(s) com erro")
        self.erros = erros


def gravar_itens(db: Session, automation_id: int, linhas: list[Any], *, ator_tipo: str, ator_id: str) -> dict[str, int]:
    """Confere tudo (prévia) e grava novos e alterados, com auditoria por item. Com erro, não grava nada."""
    registro = SqlAlchemyItemRegistry(db)
    spec = registro.spec(automation_id)
    resultado = previa(registro.todos(automation_id), linhas, spec)
    if resultado["erros"]:
        raise ItensComErro(resultado["erros"])
    agora = datetime.now(UTC)
    auditoria = build_governance_adapters(db).audit
    for bruto in resultado["novos"] + resultado["alterados"]:
        item = validar(spec, bruto)
        _, antes = registro.gravar(automation_id, item, por=ator_id, agora=agora)
        auditoria.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type=ator_tipo, actor_id=ator_id, action="automacao.item.importado",
            resource_type="automation_item", resource_id=f"{automation_id}:{item.chave}", before=antes,
            after={"rotulo": item.rotulo, "grupo": item.grupo, "ativo": item.ativo}, occurred_at=agora))
    return {"criados": len(resultado["novos"]), "alterados": len(resultado["alterados"]), "iguais": resultado["iguais"]}


def importar_empresas_db(db: Session, automation_id: int, conteudo: bytes, *, ator_id: int | None) -> dict[str, Any] | None:
    """O ``empresas.db`` restaurado na máquina entra no cadastro. Nunca levanta: devolve ``{criados, alterados,
    iguais}`` ou ``{erro}`` (a restauração já deu certo; o cadastro é um extra que a tela mostra); ``None`` quando a
    automação não tem itens para executar (nada a fazer)."""
    registro = SqlAlchemyItemRegistry(db)
    spec = registro.spec(automation_id)
    if spec is None:
        return None
    try:
        linhas = ler_empresas_db(conteudo, spec)
    except ValueError as exc:
        return {"erro": str(exc)}
    if not linhas:
        return {"criados": 0, "alterados": 0, "iguais": 0}
    try:
        with db.begin_nested():  # erro no meio não deixa metade gravada nem estraga a operação de dados
            return gravar_itens(db, automation_id, linhas, ator_tipo="user" if ator_id is not None else "system",
                                ator_id=str(ator_id) if ator_id is not None else "portal")
    except ItensComErro as exc:
        return {"erro": f"{len(exc.erros)} linha(s) do empresas.db com erro; confira em Itens › Importar."}
