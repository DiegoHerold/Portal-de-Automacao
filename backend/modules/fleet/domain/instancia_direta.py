"""Instância direta (ADR-018): estados, transições e validades da inscrição e da sessão.

Desenho aprovado na seção 7 da Fase 0. Regras puras; a assinatura é conferida na
infraestrutura (``cryptography``). O que é comum com o Agent (estados, transições, validade
do desafio e da sessão, ``hash_de``) mora em ``identidade.py`` e é reexportado aqui sem mudança.
"""

from __future__ import annotations

import re
from datetime import timedelta

from modules.fleet.domain.identidade import (
    APROVADA,
    DESTINO,
    DURACAO_SESSAO,
    ESTADOS,
    PENDENTE,
    QUARENTENA,
    REVOGADA,
    TRANSICOES,
    VALIDADE_DESAFIO,
    TransicaoInvalida,
    hash_de,
    pode_abrir_sessao,
    pode_receber_jobs,
    transicao,
)

__all__ = [
    "APROVADA",
    "DESTINO",
    "DURACAO_SESSAO",
    "ESTADOS",
    "FORMATO_CODIGO",
    "PENDENTE",
    "PROTOCOLO",
    "QUARENTENA",
    "REVOGADA",
    "TRANSICOES",
    "TransicaoInvalida",
    "VALIDADE_CODIGO",
    "VALIDADE_DESAFIO",
    "hash_de",
    "mensagem_assinada",
    "normalizar_codigo",
    "pode_abrir_sessao",
    "pode_receber_jobs",
    "transicao",
]

VALIDADE_CODIGO = timedelta(minutes=30)

# O que a instância assina: amarra o desafio à instância e à versão do protocolo.
PROTOCOLO = "portal-automacoes/direto/1"
FORMATO_CODIGO = re.compile(r"[A-Z0-9]{4}(-[A-Z0-9]{4}){3}")


def mensagem_assinada(instancia_id: str, desafio_id: str, nonce: str) -> bytes:
    return f"{PROTOCOLO}|{instancia_id}|{desafio_id}|{nonce}".encode("utf-8")


def normalizar_codigo(codigo: str) -> str | None:
    """Aceita com ou sem hífens, maiúsculo ou não. None se o formato não bate."""
    limpo = re.sub(r"[^A-Za-z0-9]", "", codigo or "").upper()
    if len(limpo) != 16:
        return None
    formatado = "-".join(limpo[i:i + 4] for i in range(0, 16, 4))
    return formatado if FORMATO_CODIGO.fullmatch(formatado) else None
