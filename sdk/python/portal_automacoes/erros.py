"""Tipos de erro da automação (0.10.0): dizem ao SDK o que fazer, sem a automação decidir à mão.

- ``ItemIgnorado``: o item não precisa ser feito (ex.: empresa sem movimento). Situação ignorado, com o motivo.
- ``ErroDeNegocio``: o item não dá para fazer por causa do dado ou da regra (ex.: rubrica sem parametrização). Tentar de
  novo não adianta; o item fica com erro e o lote segue.
- ``ErroTemporario``: falha passageira (rede, tela que demorou). ``a.tentar`` repete; se não passar, vira erro do item.
- ``ErroFatal``: não adianta seguir com nenhum item (programa não abre, senha errada). O lote para.
- ``JanelaPerdida`` (0.16.0): a janela deste item fechou ou travou. Com várias janelas, o item fica com erro, esta janela
  sai e as outras seguem; sem outra janela, o lote para. ``a.tentar`` não repete.
- ``ErroDoLote``: levantado pelo ``rodar_lote`` quando nenhum item deu certo (a execução termina com erro).
- ``PessoaNaoResolveu`` (0.17.0, ADR-094): a espera por uma pessoa (``a.aguardar_pessoa``, ex.: CAPTCHA) passou do prazo.
  É um ``ErroFatal``: a execução inteira termina com erro, com o motivo.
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


class JanelaPerdida(ErroDaAutomacao):
    pass


class ErroFatal(ErroDaAutomacao):
    pass


class ErroDoLote(ErroDaAutomacao):
    pass


class PessoaNaoResolveu(ErroFatal):
    pass
