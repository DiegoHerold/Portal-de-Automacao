"""Esperar uma pessoa agir na máquina (0.17.0, ADR-094), por exemplo resolver um CAPTCHA.

A automação não contorna o desafio: avisa e espera. ``a.aguardar_pessoa(...)`` manda ao Portal a pausa com o motivo
``pessoa``; ele mostra a espera em Pendências na hora, avisa quem acompanha a automação (sino e, com o envio ligado,
e-mail com o print) e para a execução se o prazo passar sem resposta. Do lado da automação, ``conferir()`` levanta
``PessoaNaoResolveu`` (um ``ErroFatal``) quando o prazo acaba, e a execução termina com erro e o motivo.

    with a.aguardar_pessoa("CAPTCHA no gov.br", orientacao="Resolva o desafio no Chrome da máquina.",
                           imagem=pagina.screenshot()) as espera:
        while captcha_visivel():
            espera.conferir()      # passou do prazo: PessoaNaoResolveu
            a.dormir(1)
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from .erros import PessoaNaoResolveu

if TYPE_CHECKING:  # pragma: no cover
    from .automacao import Automacao

PRAZO_PADRAO_S = 600
PRAZO_MINIMO_S = 30
PRAZO_MAXIMO_S = 3600


def prazo_valido(prazo_s: Any) -> int:
    if isinstance(prazo_s, bool) or not isinstance(prazo_s, int):
        raise ValueError("prazo_s precisa ser um número inteiro de segundos")
    if not PRAZO_MINIMO_S <= prazo_s <= PRAZO_MAXIMO_S:
        raise ValueError(f"prazo_s vai de {PRAZO_MINIMO_S} a {PRAZO_MAXIMO_S} segundos")
    return prazo_s


class EsperaPorPessoa:
    """Uma espera aberta. ``concluir()`` fecha (sozinho no ``with``); fechar de novo não faz nada."""

    def __init__(self, automacao: Automacao, motivo: str, prazo_s: int, item: str | None,
                 relogio: Any = time.monotonic) -> None:
        self._a = automacao
        self.motivo = motivo
        self.prazo_s = prazo_s
        self.item = item
        self._relogio = relogio
        self._inicio = relogio()
        self.aberta = True

    @property
    def decorrido_s(self) -> float:
        return max(self._relogio() - self._inicio, 0.0)

    @property
    def restante_s(self) -> float:
        return max(self.prazo_s - self.decorrido_s, 0.0)

    @property
    def vencida(self) -> bool:
        return self.decorrido_s >= self.prazo_s

    def conferir(self) -> None:
        """Levanta ``PessoaNaoResolveu`` se o prazo passou (fecha a espera com resultado ``prazo``)."""
        if self.aberta and self.vencida:
            self.concluir("prazo")
            raise PessoaNaoResolveu(mensagem_do_prazo(self.motivo, self.prazo_s))

    def concluir(self, resultado: str = "resolvido") -> None:
        if not self.aberta:
            return
        if resultado not in ("resolvido", "prazo", "desistiu"):
            raise ValueError("resultado: resolvido, prazo ou desistiu")
        self.aberta = False
        self._a._emitir("pausa.concluida", {"motivo": "pessoa", "item": self.item, "resultado": resultado})

    def __enter__(self) -> EsperaPorPessoa:
        return self

    def __exit__(self, tipo: Any, erro: Any, _rastro: Any) -> None:
        if tipo is None:
            self.concluir("resolvido")
        elif isinstance(erro, PessoaNaoResolveu):
            self.concluir("prazo")
        else:
            self.concluir("desistiu")


def mensagem_do_prazo(motivo: str, prazo_s: int) -> str:
    minutos = prazo_s // 60
    tempo = f"{minutos} min" if prazo_s % 60 == 0 else f"{prazo_s} s"
    return f"Ninguém resolveu em {tempo}: {motivo}"
