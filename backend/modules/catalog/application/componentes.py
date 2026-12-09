"""Catálogo de componentes (Fase 3, 09/12/2026): cadastrar, mudar, desativar e apagar.

Apagar um componente que alguma versão publicada pede é recusado (``ComponenteEmUso``): desative com
``ativo: false`` (aí ele deixa de ser conferido, e a prévia mostra "não conferido").
"""

from __future__ import annotations

from typing import Any

from modules.catalog.domain.componentes import ComponenteInvalido, validar_chave, validar_componente


class ComponenteNaoEncontrado(LookupError):
    pass


class ComponenteJaExiste(ValueError):
    pass


class ComponenteEmUso(ValueError):
    pass


class CatalogoDeComponentes:
    def __init__(self, repo: Any, transacao: Any) -> None:
        self.repo = repo
        self.transacao = transacao

    def listar(self) -> list[dict[str, Any]]:
        return self.repo.listar()

    def criar(self, corpo: Any) -> dict[str, Any]:
        dados = validar_componente(corpo)
        if self.repo.obter(dados["chave"], travar=True) is not None:
            raise ComponenteJaExiste("Já existe um componente com essa chave.")
        criado = self.repo.criar(dados)
        self.transacao.commit()
        return criado

    def alterar(self, chave: str, corpo: Any) -> dict[str, Any]:
        try:
            validar_chave(chave)
        except ComponenteInvalido as exc:
            raise ComponenteNaoEncontrado("Componente não encontrado.") from exc
        atual = self.repo.obter(chave, travar=True)
        if atual is None:
            raise ComponenteNaoEncontrado("Componente não encontrado.")
        alterado = self.repo.alterar(chave, validar_componente(corpo, atual=atual))
        self.transacao.commit()
        return alterado

    def apagar(self, chave: str) -> None:
        atual = self.repo.obter(chave, travar=True)
        if atual is None:
            raise ComponenteNaoEncontrado("Componente não encontrado.")
        if atual["usado_por"]:
            raise ComponenteEmUso(f"{atual['usado_por']} versão(ões) publicada(s) pedem este componente. "
                                  "Desative-o (ativo: false) em vez de apagar.")
        self.repo.apagar(chave)
        self.transacao.commit()
