"""Identidade de quem fala com o Portal sem login de pessoa: o Agent e a instância direta.

O que é comum aos dois (ADR-018 e seção 6 do plano do Agent):

- estados ``pendente``, ``aprovada``, ``quarentena`` e ``revogada`` e as transições entre eles;
- desafio de 60 s e sessão de 10 min (só o hash do token vai para o banco);
- ``hash_de`` dos segredos.

O que é só do Agent:

- código de conferência derivado da chave pública (a máquina mostra, o administrador digita);
- a mensagem que a chave da máquina assina (prefixo próprio: assinatura de um não vale no outro);
- os estados do pedido de cadastro e a validade dele;
- a regra da identidade duplicada (mesma chave em duas máquinas).

Regras puras: a chave e a assinatura são conferidas na infraestrutura (``cryptography``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from collections.abc import Iterable
from datetime import datetime, timedelta

# ------------------------------------------------------------------------ comum

PENDENTE = "pendente"
APROVADA = "aprovada"
QUARENTENA = "quarentena"
REVOGADA = "revogada"
ESTADOS = (PENDENTE, APROVADA, QUARENTENA, REVOGADA)

VALIDADE_DESAFIO = timedelta(seconds=60)
DURACAO_SESSAO = timedelta(minutes=10)


class TransicaoInvalida(ValueError):
    pass


# Quem pode ir para onde. Revogada é final: para voltar, cadastra de novo.
TRANSICOES = {
    "aprovar": {PENDENTE, QUARENTENA},
    "quarentena": {APROVADA},
    "revogar": {PENDENTE, APROVADA, QUARENTENA},
}
DESTINO = {"aprovar": APROVADA, "quarentena": QUARENTENA, "revogar": REVOGADA}


def transicao(atual: str, acao: str, *, maquina: str | None = None, sujeito: str = "Instância") -> str:
    if acao not in TRANSICOES:
        raise TransicaoInvalida(f"Ação desconhecida: {acao}.")
    if atual not in TRANSICOES[acao]:
        raise TransicaoInvalida(f"{sujeito} {atual} não pode receber '{acao}'.")
    if acao == "aprovar" and not maquina:
        raise TransicaoInvalida("Para aprovar, escolha a máquina onde a instância roda.")
    return DESTINO[acao]


def pode_abrir_sessao(estado: str) -> bool:
    """Instância direta: pendente abre sessão para saber que ainda espera aprovação; revogada nunca."""
    return estado in (PENDENTE, APROVADA, QUARENTENA)


def pode_receber_jobs(estado: str) -> bool:
    """Só a aprovada recebe trabalho novo."""
    return estado == APROVADA


def hash_de(segredo: str) -> str:
    return hashlib.sha256(segredo.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------ Agent

# Pedido de cadastro do Agent (a máquina pede; o administrador aprova ou recusa).
PEDIDO_PENDENTE = "pendente"
PEDIDO_APROVADO = "aprovado"
PEDIDO_RECUSADO = "recusado"
PEDIDO_VENCIDO = "vencido"
ESTADOS_DO_PEDIDO = (PEDIDO_PENDENTE, PEDIDO_APROVADO, PEDIDO_RECUSADO, PEDIDO_VENCIDO)
VALIDADE_PEDIDO = timedelta(days=7)

# Força da identidade: chave no TPM (declarado pela máquina) ou em software.
FORTE = "forte"
FRACA = "fraca"

# Janela da identidade duplicada: a mesma instância volta depois de outra ter entrado.
JANELA_DUPLICADA = timedelta(minutes=30)

PROTOCOLO_AGENT = "portal-automacoes/agent/1"
PREFIXO_CODIGO = b"portal-automacoes/agent-enrollment/1\n"
FORMATO_CODIGO_CONFERENCIA = re.compile(r"[A-Z2-7]{5}-[A-Z2-7]{5}")
# Ids que entram na mensagem assinada (iguais a contracts/protocol/v1/common.schema.json): nunca com
# "|", que separa os campos.
FORMATO_AGENT_ID = re.compile(r"agt_[A-Za-z0-9_-]{1,64}")
FORMATO_INSTANCIA = re.compile(r"agi_[A-Za-z0-9_-]{1,64}")


def forca_da_identidade(tem_tpm: bool) -> str:
    return FORTE if tem_tpm else FRACA


def codigo_de_conferencia(spki_der: bytes) -> str:
    """``base32(SHA-256(prefixo + DER da chave pública))``, 10 primeiros símbolos, ``XXXXX-XXXXX``.

    A máquina calcula o mesmo e mostra; o Portal sempre recalcula da chave."""
    resumo = hashlib.sha256(PREFIXO_CODIGO + spki_der).digest()
    simbolos = base64.b32encode(resumo).decode("ascii")[:10]
    return f"{simbolos[:5]}-{simbolos[5:]}"


def normalizar_codigo_de_conferencia(codigo: str | None) -> str | None:
    """Aceita minúsculas e sem hífen (o administrador digita). None se o formato não bate."""
    limpo = re.sub(r"[^A-Za-z0-9]", "", codigo or "").upper()
    if len(limpo) != 10:
        return None
    formatado = f"{limpo[:5]}-{limpo[5:]}"
    return formatado if FORMATO_CODIGO_CONFERENCIA.fullmatch(formatado) else None


def codigos_iguais(digitado: str | None, esperado: str) -> bool:
    normalizado = normalizar_codigo_de_conferencia(digitado)
    return normalizado is not None and hmac.compare_digest(normalizado, esperado)


def agent_id_valido(valor: object) -> bool:
    return isinstance(valor, str) and FORMATO_AGENT_ID.fullmatch(valor) is not None


def instancia_valida(valor: object) -> bool:
    return isinstance(valor, str) and FORMATO_INSTANCIA.fullmatch(valor) is not None


def mensagem_assinada_do_agent(agent_id: str, agent_instance_id: str, desafio_id: str, nonce: str) -> bytes:
    """O que a chave da máquina assina. Prende o desafio ao Agent, à instância e ao protocolo."""
    return f"{PROTOCOLO_AGENT}|{agent_id}|{agent_instance_id}|{desafio_id}|{nonce}".encode("utf-8")


def agent_recebe_sessao(estado: str) -> bool:
    """Só o Agent aprovado recebe token. Pendente, recusado, em quarentena ou revogado: só o status."""
    return estado == APROVADA


def transicao_do_agent(atual: str, acao: str, *, maquina: str | None) -> str:
    """Quarentena, revogar e aprovar de novo (a primeira aprovação é a do pedido)."""
    if acao == "aprovar" and atual == QUARENTENA and not maquina:
        raise TransicaoInvalida("O Agent está sem máquina: revogue e cadastre de novo.")
    return transicao(atual, acao, maquina=maquina, sujeito="Agent com identidade")


def instancia_voltou(historico: Iterable[tuple[datetime, str]], atual: str) -> bool:
    """Padrão A→B→A: a instância ``atual`` já apareceu, outra apareceu depois dela e ela voltou.

    Um Agent de verdade troca de instância a cada partida e nunca volta para uma antiga; duas
    máquinas com a mesma chave se revezam."""
    viu_atual = False
    for _, instancia in sorted(historico):
        if instancia == atual:
            viu_atual = True
        elif viu_atual:
            return True
    return False
