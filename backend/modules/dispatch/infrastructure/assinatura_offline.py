"""Serialização e assinatura da autorização de início offline (ADR-050)."""

import json
from collections.abc import Mapping
from hashlib import sha256
from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec

from modules.shared.infrastructure.confianca import assinar_digest, canonicalizar, key_id

DOMINIO = b"biason.execution-offline.v1\0"
CAMPOS_DO_COMMIT = ("execution_offer_id", "execution_id", "execution_attempt_id", "task_execution_id",
                   "lease_id", "lease_expires_at")


def selar_commit_offline(commit: Mapping[str, Any], autorizacao: Mapping[str, Any],
                        chave_de_despacho: ec.EllipticCurvePrivateKey) -> dict[str, Any]:
    """Sela os dados de um commit reservado pelo Portal com a chave de despacho delegada."""
    if not isinstance(chave_de_despacho.curve, ec.SECP256R1):
        raise ValueError("A chave de despacho offline deve usar a curva P-256.")
    dados = dict(autorizacao)
    if dados.get("schema_version") != 1 or dados.get("scope") != "execute_offline":
        raise ValueError("Escopo ou versão incompatível com início offline v1.")
    for campo in CAMPOS_DO_COMMIT:
        valor = commit.get(campo)
        if not isinstance(valor, str) or not valor.strip() or (campo in dados and dados[campo] != valor):
            raise ValueError(f"Autorização incompatível com o commit no campo {campo}.")
        dados[campo] = valor
    canonico = canonicalizar(dados)
    return {
        **commit,
        "offline_authorization": {
            "authorization": json.loads(canonico),
            "signature": {
                "algorithm": "ES256",
                "key_id": key_id(chave_de_despacho.public_key()),
                "value": assinar_digest(chave_de_despacho, sha256(DOMINIO + canonico).digest()),
            },
        },
    }
