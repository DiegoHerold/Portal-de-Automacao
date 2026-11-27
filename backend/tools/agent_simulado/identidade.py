"""Identidade da máquina simulada: chave P-256, código de conferência e assinatura do desafio.

Implementação própria, independente da do Portal (``modules/fleet/domain/identidade.py``), com as
fórmulas de ``contracts/enrollment/v1/README.md``. Se os dois lados divergirem, o cadastro ou a
sessão falham no teste de ponta a ponta. A chave fica em software (como numa máquina sem TPM); o
``has_tpm`` do pedido é só o que a máquina declara.
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

PREFIXO_DO_CODIGO = b"portal-automacoes/agent-enrollment/1\n"
PREFIXO_DA_MENSAGEM = "portal-automacoes/agent/1"


def codigo_de_conferencia(pem_publica: str) -> str:
    """``base32(SHA-256(prefixo + DER da SPKI))``, 10 primeiros símbolos, ``XXXXX-XXXXX``.

    Vale o DER, não o texto do PEM: LF ou CRLF dão o mesmo código."""
    chave = serialization.load_pem_public_key(pem_publica.encode("ascii"))
    der = chave.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    simbolos = base64.b32encode(hashlib.sha256(PREFIXO_DO_CODIGO + der).digest()).decode("ascii")[:10]
    return f"{simbolos[:5]}-{simbolos[5:]}"


def mensagem_do_desafio(agent_id: str, agent_instance_id: str, challenge_id: str, nonce: str) -> str:
    """O que a máquina assina para abrir a sessão (sem quebra de linha no fim). O prefixo é
    diferente do modo direto: assinatura de um não vale no outro."""
    return "|".join((PREFIXO_DA_MENSAGEM, agent_id, agent_instance_id, challenge_id, nonce))


def nova_instancia() -> str:
    """``agent_instance_id`` novo: o Agent gera um a cada partida do núcleo (aqui, a cada conexão)."""
    return f"agi_{uuid.uuid4().hex}"


@dataclass
class Identidade:
    """Par de chaves ECDSA P-256 da máquina. A privada nunca sai do objeto."""

    chave_privada: ec.EllipticCurvePrivateKey = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))

    @property
    def pem_publica(self) -> str:
        return self.chave_privada.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")

    @property
    def codigo(self) -> str:
        """Código de conferência que a máquina mostra (no Agent real, no ``status.json``)."""
        return codigo_de_conferencia(self.pem_publica)

    def assinar(self, mensagem: str) -> str:
        """ECDSA P-256 com SHA-256 sobre os bytes UTF-8, em DER, em base64 padrão."""
        assinatura = self.chave_privada.sign(mensagem.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        return base64.b64encode(assinatura).decode("ascii")
