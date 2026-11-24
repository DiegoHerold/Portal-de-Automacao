"""Receber a declaração da automação ao conectar (Fase 8).

Campos: junta com o que está no Portal (só acrescenta; ver ``formulario.juntar``), grava se
mudou e audita. Item: se o manifesto não define, vale o que a automação declarou. Tabela:
vira uma prévia na aba Itens, para alguém aprovar; sem diferença, não fica nada pendente.
Primeira tabela, com o Portal ainda sem nenhum item e sem erro: entra direto.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from modules.catalog.domain.declaracao import validar_declaracao
from modules.catalog.domain.formulario import juntar
from modules.catalog.domain.itens import previa, validar
from modules.governance.domain.audit import AuditEvent


class ReceberDeclaracao:
    def __init__(self, registro: Any, audit: Any, agora: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.registro = registro
        self.audit = audit
        self.agora = agora

    def execute(self, automation_id: int, instancia_id: str | None, bruto: Any) -> dict[str, Any]:
        declaracao = validar_declaracao(bruto)
        atual = self.registro.formulario(automation_id)
        entrada, mudou_entrada = juntar(atual.entrada, declaracao.parametros)
        colunas, mudou_colunas = juntar(atual.colunas, declaracao.colunas)
        item_atual = self.registro.item_da_automacao(automation_id)
        item_novo = None
        if declaracao.item is not None and item_atual is None:
            item_novo = {"nome": declaracao.item.nome, "chave": declaracao.item.chave, "grupo": declaracao.item.grupo}
        # ``!=``: também as colunas de uma lista de registros que a automação passou a mandar.
        mudou = (any(mudou_entrada.values()) or any(mudou_colunas.values()) or item_novo is not None
                 or entrada != atual.entrada or colunas != atual.colunas)
        # Primeira declaração com os campos ainda vindos do manifesto: passa a valer o Portal.
        if mudou or (atual.origem == "manifesto" and (declaracao.parametros or declaracao.colunas)):
            versao = self.registro.gravar_formulario(automation_id, entrada, colunas, f"automacao:{instancia_id}", item_novo)
            self.audit.append(AuditEvent(
                id=f"aud_{uuid4().hex}", actor_type="direct_instance", actor_id=instancia_id,
                action="automacao.declarada", resource_type="automation", resource_id=str(automation_id),
                before={"entrada": [c.chave for c in atual.entrada], "colunas": [c.chave for c in atual.colunas]},
                after={"versao": versao, "entrada": mudou_entrada, "colunas": mudou_colunas,
                       "versao_automacao": declaracao.versao, "item": item_novo},
                occurred_at=self.agora()))
        tabela = None
        if declaracao.tabela is not None:
            atuais = self.registro.todos(automation_id)
            spec = self.registro.spec(automation_id)
            resultado = previa(atuais, declaracao.tabela, spec)
            tabela = {"novos": len(resultado["novos"]), "alterados": len(resultado["alterados"]),
                      "iguais": resultado["iguais"], "erros": len(resultado["erros"])}
            if not atuais and resultado["novos"] and not resultado["erros"]:
                self._primeiro_cadastro(automation_id, instancia_id, spec, resultado["novos"])
                tabela["gravada"] = True
            elif resultado["novos"] or resultado["alterados"] or resultado["erros"]:
                self.registro.guardar_proposta(automation_id, declaracao.tabela, tabela, instancia_id, self.agora())
            else:
                self.registro.descartar_proposta(automation_id)  # já está igual: nada a aprovar
        return {"entrada": mudou_entrada, "colunas": mudou_colunas, "item": item_novo, "tabela": tabela}

    def _primeiro_cadastro(self, automation_id: int, instancia_id: str | None, spec: Any, linhas: list[Any]) -> None:
        """O Portal ainda não tem nenhum item: a tabela da automação entra direto (não há o que
        comparar nem o que perder). Daí em diante, diferença vira prévia para alguém aprovar.
        Tabela com erro também vai para a prévia, para a pessoa ver o que está errado."""
        agora, por = self.agora(), f"automacao:{instancia_id}"
        for bruto in linhas:
            self.registro.gravar(automation_id, validar(spec, bruto), por=por, agora=agora)
        self.registro.descartar_proposta(automation_id)
        self.audit.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="direct_instance", actor_id=instancia_id,
            action="automacao.itens.primeiro_cadastro", resource_type="automation", resource_id=str(automation_id),
            before=None, after={"criados": len(linhas)}, occurred_at=agora))
