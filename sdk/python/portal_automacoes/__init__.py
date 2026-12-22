"""SDK do Portal de Automações: eventos de etapa, item, progresso, log, passo e atenção,
iguais no modo agente e no modo direto (contracts/automation-events/v1)."""

from .automacao import VERSAO_SDK, Automacao, Etapa, ParadaSolicitada
from .configuracao import ConfiguracaoAusente
from .emails import EmailIndisponivel, EmailRecusado
from .erros import (ErroDaAutomacao, ErroDeNegocio, ErroDoLote, ErroFatal, ErroTemporario, ItemIgnorado, JanelaPerdida,
                    PessoaNaoResolveu)
from .eventos import EventoInvalido
from .imagens import ImagemRecusada
from .lote import Item, ResultadoDoLote
from .partes import Parte, parte_do_trabalho
from .pessoa import EsperaPorPessoa
from .prontidao import Verificador
from .segredos import Segredo, SegredoIndisponivel
from .trabalhador import job_atual

__all__ = ["VERSAO_SDK", "Automacao", "ConfiguracaoAusente", "EmailIndisponivel", "EmailRecusado", "ErroDaAutomacao",
           "ErroDeNegocio", "ErroDoLote", "ErroFatal", "ErroTemporario", "EsperaPorPessoa", "Etapa", "EventoInvalido",
           "ImagemRecusada", "Item", "ItemIgnorado", "JanelaPerdida", "ParadaSolicitada", "Parte", "PessoaNaoResolveu",
           "ResultadoDoLote", "Segredo", "SegredoIndisponivel", "Verificador", "job_atual", "parte_do_trabalho"]
