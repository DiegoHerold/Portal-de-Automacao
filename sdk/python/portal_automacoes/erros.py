"""Tipos de erro da automação (0.10.0): dizem ao SDK o que fazer, sem a automação decidir à mão.

- ``ItemIgnorado``: o item não precisa ser feito (ex.: empresa sem movimento). Situação ignorado, com o motivo.
- ``ErroDeNegocio``: o item não dá para fazer por causa do dado ou da regra (ex.: rubrica sem parametrização). Tentar de
  novo não adianta; o item fica com erro e o lote segue.
- ``ErroTemporario``: falha passageira (rede, tela que demorou). ``a.tentar`` repete; se não passar, vira erro do item.
- ``ErroFatal``: não adianta seguir com nenhum item (programa não abre, senha errada). O lote para.
- ``ErroDoLote``: levantado pelo ``rodar_lote`` quando nenhum item deu certo (a execução termina com erro).
"""

from __future__ import annotations


class ErroDaAutomacao(Exception):
    """Base dos erros que a automação levanta de propósito."""


class ItemIgnorado(ErroDaAutomacao):
    pass


class ErroDeNegocio(ErroDaAutomacao):
    pass


class ErroTemporario(ErroDaAutomacao):
    pass


class ErroFatal(ErroDaAutomacao):
    pass


class ErroDoLote(ErroDaAutomacao):
    pass
