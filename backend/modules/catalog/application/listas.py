"""Acrescentar registros à lista de um item (ex.: as rubricas ignoradas de uma empresa).

O cadastro de itens é do Catalog; as Pendências chamam este caso de uso quando uma pessoa
aperta uma ação da atenção ("Ignorar" numa rubrica a parametrizar). O registro só entra se
ainda não está na lista (compara pela ``coluna``) e passa pelas mesmas regras de quem edita o
item na tela: colunas da lista conferidas e auditoria.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from modules.catalog.domain.formulario import converter
from modules.catalog.domain.itens import validar
from modules.governance.domain.audit import AuditEvent


class ItemForaDoCadastro(LookupError):
    pass


def _chave(valor: Any) -> str | None:
    texto = str(valor).strip() if valor is not None else ""
    return texto or None


class ListaDoItem:
    def __init__(self, registro: Any, auditoria: Any, agora: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.registro = registro  # SqlAlchemyItemRegistry
        self.auditoria = auditoria
        self.agora = agora

    def _alvo(self, automation_id: int, chave: str, no_grupo: bool) -> Any:
        """O item, ou o que lidera o grupo dele (a matriz) quando ``no_grupo``."""
        item = self.registro.obter(automation_id, chave)
        if item is not None and no_grupo and item.grupo_chave:
            item = self.registro.obter(automation_id, item.grupo_chave)
        return item

    def presentes(self, automation_id: int, chave: str, lista: str, coluna: str, no_grupo: bool = False) -> set[str] | None:
        """Os valores da ``coluna`` que já estão na lista. None: o item não está no cadastro."""
        item = self._alvo(automation_id, chave, no_grupo)
        if item is None:
            return None
        registros = (item.atributos or {}).get(lista)
        return {v for r in registros if isinstance(r, dict) and (v := _chave(r.get(coluna)))} if isinstance(registros, list) else set()

    def acrescentar(self, automation_id: int, chave: str, lista: str, coluna: str, linhas: list[dict[str, Any]],
                    *, no_grupo: bool = False, por: str, via: str) -> dict[str, Any]:
        item = self._alvo(automation_id, chave, no_grupo)
        if item is None:
            raise ItemForaDoCadastro(f"O item {chave} não está no cadastro desta automação.")
        campo = next((c for c in self.registro.formulario(automation_id).colunas if c.chave == lista), None)
        colunas = [s.chave for s in campo.estrutura] if campo is not None and campo.estrutura else [coluna]
        atuais = (item.atributos or {}).get(lista)
        atuais = list(atuais) if isinstance(atuais, list) else []
        vistos = {v for r in atuais if isinstance(r, dict) and (v := _chave(r.get(coluna)))}
        novos = []
        for linha in linhas:
            valor = _chave(linha.get(coluna))
            if valor is None or valor in vistos:
                continue
            vistos.add(valor)
            novos.append({k: linha.get(k) for k in colunas if linha.get(k) is not None})
        if novos:
            registros = atuais + novos
            if campo is not None:
                registros = converter(campo, registros)  # ValueError: a linha não serve para a lista
            atributos = {**(item.atributos or {}), lista: registros}
            novo = validar(self.registro.spec(automation_id), {"chave": item.chave, "rotulo": item.rotulo,
                                                               "grupo": item.grupo_chave, "atributos": atributos,
                                                               "ativo": item.ativo})
            agora = self.agora()
            self.registro.gravar(automation_id, novo, por=por, agora=agora)
            self.auditoria.append(AuditEvent(
                id=f"aud_{uuid4().hex}", actor_type="user", actor_id=por, action="automacao.item.alterado",
                resource_type="automation_item", resource_id=f"{automation_id}:{item.chave}",
                before={lista: atuais}, after={lista: registros, "acrescentados": novos, "via": via}, occurred_at=agora))
        return {"item": item.chave, "lista": lista, "acrescentados": len(novos), "ja_estavam": len(linhas) - len(novos)}

    def gravar(self, automation_id: int, chave: str, lista: str, coluna: str, registros: list[dict[str, Any]],
               *, no_grupo: bool = False, por: str, via: str) -> dict[str, Any]:
        """ADR-080: as respostas de uma pendência na lista do item (ex.: a rubrica com as contas). O registro com a mesma
        ``coluna`` é atualizado (só os campos respondidos; o resto dele fica), o novo entra no fim. Nada mais da lista nem
        do item muda, e o antes e o depois vão para a auditoria."""
        item = self._alvo(automation_id, chave, no_grupo)
        if item is None:
            raise ItemForaDoCadastro(f"O item {chave} não está no cadastro desta automação.")
        campo = next((c for c in self.registro.formulario(automation_id).colunas if c.chave == lista), None)
        permitidas = {s.chave for s in campo.estrutura} if campo is not None and campo.estrutura else None
        atuais = (item.atributos or {}).get(lista)
        atuais = [dict(r) for r in atuais if isinstance(r, dict)] if isinstance(atuais, list) else []
        posicao = {v: i for i, r in enumerate(atuais) if (v := _chave(r.get(coluna)))}
        novos, atualizados, depois = 0, 0, [dict(r) for r in atuais]
        for registro in registros:
            valor = _chave(registro.get(coluna))
            if valor is None:
                raise ValueError(f"a linha não tem a coluna {coluna}, que identifica o registro na lista")
            dados = {k: v for k, v in registro.items() if v is not None and (permitidas is None or k in permitidas)}
            if valor in posicao:
                antigo = depois[posicao[valor]]
                if {**antigo, **dados} != antigo:
                    depois[posicao[valor]] = {**antigo, **dados}
                    atualizados += 1
            else:
                posicao[valor] = len(depois)
                depois.append(dados)
                novos += 1
        if novos or atualizados:
            if campo is not None:
                depois = converter(campo, depois)  # ValueError: a resposta não serve para a lista do cadastro
            atributos = {**(item.atributos or {}), lista: depois}
            novo = validar(self.registro.spec(automation_id), {"chave": item.chave, "rotulo": item.rotulo,
                                                               "grupo": item.grupo_chave, "atributos": atributos,
                                                               "ativo": item.ativo})
            agora = self.agora()
            self.registro.gravar(automation_id, novo, por=por, agora=agora)
            self.auditoria.append(AuditEvent(
                id=f"aud_{uuid4().hex}", actor_type="user", actor_id=por, action="automacao.item.alterado",
                resource_type="automation_item", resource_id=f"{automation_id}:{item.chave}",
                before={lista: atuais}, after={lista: depois, "acrescentados": novos, "atualizados": atualizados, "via": via},
                occurred_at=agora))
        return {"item": item.chave, "lista": lista, "acrescentados": novos, "atualizados": atualizados}
