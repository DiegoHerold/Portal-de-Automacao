"""A chave de conteúdo que assina no Portal (Agent 0.5.0, ADR-066).

Fica numa pasta do servidor (``PUBLICACAO_PASTA_DA_CHAVE``), fora do repositório e do armazenamento:
``chave-conteudo-privada.pem`` (PKCS#8 cifrado, PBES2 com PBKDF2-HMAC-SHA256 e AES-256, o formato de
``tools/publicacao``) e ``chave-conteudo.pem`` (a pública, para saber sem senha se a declaração vigente a aceita). A
senha vem da tela a cada publicação e só abre a chave na memória: nunca é guardada, registrada ou devolvida.
"""

from __future__ import annotations

from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from modules.catalog.application.publicacao import ChaveDoPortalIndisponivel as ChaveIndisponivel
from modules.catalog.application.publicacao import SenhaDaChaveRecusada as SenhaRecusada
from modules.shared.infrastructure import confianca

NOME_DA_PRIVADA = "chave-conteudo-privada.pem"
NOME_DA_PUBLICA = "chave-conteudo.pem"
LIMITE_DO_ARQUIVO = 16_384
SENHA_MAXIMA = 1024


class ChaveDoPortal:
    def __init__(self, pasta: Path) -> None:
        self.pasta = pasta

    def _ler(self, nome: str) -> bytes:
        arquivo = self.pasta / nome
        try:
            if not arquivo.is_file() or arquivo.stat().st_size > LIMITE_DO_ARQUIVO:
                raise ChaveIndisponivel(f"{nome} não está na pasta da chave")
            return arquivo.read_bytes()
        except OSError as exc:
            raise ChaveIndisponivel(f"{nome} ilegível: {exc.strerror or exc}") from None

    def key_id(self) -> str:
        """Confere que a privada está cifrada e identifica a pública, sem abrir a chave."""
        self._ler_privada_cifrada()
        return self._id_da_publica()

    def _id_da_publica(self) -> str:
        try:
            return confianca.key_id(self._ler(NOME_DA_PUBLICA).decode("ascii"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ChaveIndisponivel(f"{NOME_DA_PUBLICA} não é uma chave pública P-256") from exc

    def _ler_privada_cifrada(self) -> bytes:
        conteudo = self._ler(NOME_DA_PRIVADA)
        if b"ENCRYPTED PRIVATE KEY" not in conteudo:
            raise ChaveIndisponivel(f"{NOME_DA_PRIVADA} não é uma chave cifrada: o Portal só usa chave com senha")
        return conteudo

    def abrir(self, senha: str) -> ec.EllipticCurvePrivateKey:
        conteudo = self._ler_privada_cifrada()
        if not senha or len(senha) > SENHA_MAXIMA:
            raise SenhaRecusada()
        try:
            chave = serialization.load_pem_private_key(conteudo, password=senha.encode("utf-8"))
        except (ValueError, TypeError, UnsupportedAlgorithm):
            raise SenhaRecusada() from None
        if not isinstance(chave, ec.EllipticCurvePrivateKey) or not isinstance(chave.curve, ec.SECP256R1):
            raise ChaveIndisponivel(f"{NOME_DA_PRIVADA} não tem uma chave ECDSA P-256")
        if confianca.key_id(chave.public_key()) != self._id_da_publica():
            raise ChaveIndisponivel(f"{NOME_DA_PRIVADA} e {NOME_DA_PUBLICA} não são o mesmo par")
        return chave


def montar_chave_do_portal(pasta: str) -> ChaveDoPortal | None:
    return ChaveDoPortal(Path(pasta).expanduser()) if pasta.strip() else None
