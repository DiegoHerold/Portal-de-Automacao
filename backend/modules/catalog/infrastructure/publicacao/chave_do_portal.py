"""A chave de conteúdo que assina no Portal (Agent 0.5.0, ADR-066).

Fica numa pasta do servidor (``PUBLICACAO_PASTA_DA_CHAVE``), fora do repositório e do armazenamento:
``chave-conteudo-privada.pem`` (PKCS#8 cifrado, PBES2 com PBKDF2-HMAC-SHA256 e AES-256, o formato de
``tools/publicacao``) e ``chave-conteudo.pem`` (a pública, para saber sem senha se a declaração vigente a aceita). A
senha vem da tela a cada publicação e só abre a chave na memória: nunca é guardada, registrada ou devolvida.
"""

from __future__ import annotations

import os
from collections.abc import Callable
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

    def existe(self) -> bool:
        """Alguma chave foi posta na pasta. Nenhum dos dois arquivos: o Portal ainda não tem chave ("sem_configuracao",
        a tela oferece instalar). Só um, ou ilegível: "chave_indisponivel", para o administrador conferir a pasta."""
        try:
            return (self.pasta / NOME_DA_PRIVADA).is_file() or (self.pasta / NOME_DA_PUBLICA).is_file()
        except OSError:
            return False

    def instalar(self, conteudo: bytes, senha: str, aceitar: Callable[[str], str | None]) -> str:
        """Põe na pasta a chave privada cifrada que veio da tela (15/12/2026), conferindo antes: tem de ser cifrada, a
        senha tem de abrir, tem de ser ECDSA P-256 e ``aceitar(key_id)`` não pode recusar (a declaração vigente precisa
        listá-la como chave de conteúdo). Grava a privada como veio (cifrada) e a pública derivada dela. A senha só abre
        a chave na memória para conferir: nunca é guardada nem registrada. Devolve o ``key_id``."""
        if not conteudo or len(conteudo) > LIMITE_DO_ARQUIVO:
            raise ChaveIndisponivel("o arquivo não parece uma chave (vazio ou grande demais)")
        if b"ENCRYPTED PRIVATE KEY" not in conteudo:
            raise ChaveIndisponivel(f"o arquivo não é uma chave privada cifrada ({NOME_DA_PRIVADA}): o Portal só "
                                    "usa chave com senha")
        if not senha or len(senha) > SENHA_MAXIMA:
            raise SenhaRecusada()
        try:
            chave = serialization.load_pem_private_key(conteudo, password=senha.encode("utf-8"))
        except (ValueError, TypeError, UnsupportedAlgorithm):
            raise SenhaRecusada() from None
        if not isinstance(chave, ec.EllipticCurvePrivateKey) or not isinstance(chave.curve, ec.SECP256R1):
            raise ChaveIndisponivel("o arquivo não tem uma chave ECDSA P-256")
        publica = chave.public_key().public_bytes(serialization.Encoding.PEM,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo)
        key_id = confianca.key_id(chave.public_key())
        recusa = aceitar(key_id)
        if recusa:
            raise ChaveIndisponivel(recusa)
        try:
            self.pasta.mkdir(parents=True, exist_ok=True)
            for nome, dados in ((NOME_DA_PRIVADA, conteudo), (NOME_DA_PUBLICA, publica)):
                temporario = self.pasta / f".{nome}.novo"
                temporario.write_bytes(dados)
                if os.name != "nt":
                    os.chmod(temporario, 0o600)
                os.replace(temporario, self.pasta / nome)
            if os.name != "nt":
                os.chmod(self.pasta, 0o700)
        except OSError as exc:
            raise ChaveIndisponivel(f"não deu para gravar na pasta da chave: {exc.strerror or exc}") from None
        return key_id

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
