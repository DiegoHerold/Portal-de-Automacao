"""Catálogo de componentes no banco (Fase 3, 09/12/2026)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.catalog.domain.componentes import CAMPOS, chaves_pedidas
from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord, ComponenteRecord


def _descrever(linha: ComponenteRecord, usado_por: int) -> dict[str, Any]:
    dados = {campo: getattr(linha, campo) for campo in CAMPOS}
    dados["regras"] = list(linha.regras or [])
    dados["sistemas"] = list(linha.sistemas or [])
    dados["arquiteturas"] = list(linha.arquiteturas or [])
    return {**dados, "criado_em": linha.criado_em, "atualizado_em": linha.atualizado_em, "usado_por": usado_por}


class SqlAlchemyComponentes:
    def __init__(self, db: Session) -> None:
        self.db = db

    def usado_por(self) -> dict[str, int]:
        """Quantas versões publicadas pedem cada componente (em ``requisitos.programas`` do ``automation.yaml``)."""
        contagem: dict[str, int] = {}
        manifestos = self.db.scalars(select(CatalogAutomationVersionRecord.manifest).where(
            CatalogAutomationVersionRecord.status == "published",
            CatalogAutomationVersionRecord.manifest.has_key("requisitos")))
        for manifesto in manifestos:
            for chave in chaves_pedidas(manifesto):
                contagem[chave] = contagem.get(chave, 0) + 1
        return contagem

    def listar(self) -> list[dict[str, Any]]:
        usos = self.usado_por()
        return [_descrever(linha, usos.get(linha.chave, 0))
                for linha in self.db.scalars(select(ComponenteRecord).order_by(ComponenteRecord.nome, ComponenteRecord.chave))]

    def obter(self, chave: str, *, travar: bool = False) -> dict[str, Any] | None:
        linha = self.db.get(ComponenteRecord, chave, with_for_update=travar or None)
        return _descrever(linha, self.usado_por().get(chave, 0)) if linha is not None else None

    def criar(self, dados: dict[str, Any]) -> dict[str, Any]:
        agora = datetime.now(UTC)
        self.db.add(ComponenteRecord(**{campo: dados[campo] for campo in CAMPOS}, criado_em=agora, atualizado_em=agora))
        self.db.flush()
        return self.obter(dados["chave"])  # type: ignore[return-value]

    def alterar(self, chave: str, dados: dict[str, Any]) -> dict[str, Any]:
        linha = self.db.get(ComponenteRecord, chave, with_for_update=True)
        for campo in CAMPOS:
            if campo != "chave":
                setattr(linha, campo, dados[campo])
        linha.atualizado_em = datetime.now(UTC)
        self.db.flush()
        return self.obter(chave)  # type: ignore[return-value]

    def apagar(self, chave: str) -> None:
        linha = self.db.get(ComponenteRecord, chave)
        if linha is not None:
            self.db.delete(linha)
            self.db.flush()

    def para_deteccao(self) -> list[dict[str, Any]]:
        """O que os outros contextos precisam (o Fleet, na prévia e no estado desejado): chave, nome, regras,
        instalação, instruções e se está ativo."""
        return [{"chave": c.chave, "nome": c.nome, "regras": list(c.regras or []), "instalacao": c.instalacao,
                 "instrucoes": c.instrucoes, "ativo": bool(c.ativo)}
                for c in self.db.scalars(select(ComponenteRecord))]
