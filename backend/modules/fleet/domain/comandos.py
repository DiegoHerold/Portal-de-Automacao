"""Comandos do Portal para o Agent (classe ``comando`` em ``contracts/messages/message-types.json``).

- Oferta, commit e cancelamento ficam presos à instância do Agent que recebeu a oferta: nunca saem
  para outra instância (a outra não conhece a tentativa). Os demais vão para a instância conectada.
- Reenvio até o ``agent.command.ack`` ou até vencer, com espera crescente (5, 10, 20, 40 e 60 s, com
  20% para mais ou para menos, para muitas máquinas não reenviarem juntas).
- A confirmação do Agent muda o estado: ``received``/``completed`` -> ``acknowledged``;
  ``rejected``/``failed`` -> ``failed``. Comando já encerrado (vencido, substituído, falhou) não volta.
"""

from __future__ import annotations

import random
from collections.abc import Callable

COMANDOS_PRESOS_A_INSTANCIA = frozenset({"execution.offer", "execution.commit", "execution.cancel"})

PENDENTE = "pending"
ENVIADO = "sent"
CONFIRMADO = "acknowledged"
FALHOU = "failed"
VENCIDO = "expired"
CANCELADO = "cancelled"
EM_ANDAMENTO = (PENDENTE, ENVIADO)

ESPERAS_DE_REENVIO_S = (5, 10, 20, 40, 60)
VARIACAO_DO_REENVIO = 0.2

# Motivos gravados em last_error.
VIOLACAO_DE_CONTRATO = "CONTRACT_VIOLATION"
SUBSTITUIDO = "superseded"


def preso_a_instancia(message_type: str) -> bool:
    return message_type in COMANDOS_PRESOS_A_INSTANCIA


def espera_de_reenvio(entrega: int, sorteio: Callable[[float, float], float] = random.uniform) -> float:
    """Segundos até reenviar depois da ``entrega``-ésima entrega (1 = a primeira)."""
    indice = min(max(entrega, 1), len(ESPERAS_DE_REENVIO_S)) - 1
    return ESPERAS_DE_REENVIO_S[indice] * sorteio(1 - VARIACAO_DO_REENVIO, 1 + VARIACAO_DO_REENVIO)


def estado_depois_da_confirmacao(atual: str, confirmacao: str) -> str | None:
    """Estado novo do comando depois do ``agent.command.ack``; ``None`` se não muda."""
    if confirmacao == "received":
        return CONFIRMADO if atual in EM_ANDAMENTO else None
    if confirmacao == "completed":
        return CONFIRMADO if atual in (*EM_ANDAMENTO, CONFIRMADO) else None
    if confirmacao in ("rejected", "failed"):
        return FALHOU if atual in (*EM_ANDAMENTO, CONFIRMADO) else None
    raise ValueError(f"confirmação desconhecida: {confirmacao}")
