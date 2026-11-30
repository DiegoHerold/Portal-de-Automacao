"""Azure Key Vault simulado para os testes da publicação assinada (27/11/2026), atrás da porta
``CofreDeChaves``, sem rede: guarda chaves ECDSA P-256 locais (as de ``confianca_de_teste.py``), devolve
a chave pública e assina o digest como o Key Vault faz (P1363 em base64url). Só aceita o access token
que a Microsoft simulada emitiu (``tokens_aceitos``), como o Key Vault só aceita o token da conta com
permissão. Para os ataques: ``assinar_com`` (o cofre assina com outra chave), ``trocar_chave`` (a chave
do cofre não é a declarada) e ``recusar`` (403 Forbidden). Nenhum teste chama vault.azure.net."""

from __future__ import annotations

from typing import Any

from cryptography.hazmat.primitives.asymmetric import ec

from modules.catalog.application.publicacao import ChaveDoCofre, CofreIndisponivel
from modules.shared.infrastructure import confianca
from tests.db.confianca_de_teste import AGENT, CHAVE_AGENT, CHAVE_CONTEUDO, CONTEUDO


class CofreSimulado:
    def __init__(self, tokens_aceitos: list[str]) -> None:
        self.tokens_aceitos = tokens_aceitos  # a lista da Microsoft simulada (cresce a cada login)
        self.chaves: dict[str, ec.EllipticCurvePrivateKey] = {CHAVE_AGENT: AGENT, CHAVE_CONTEUDO: CONTEUDO}
        self.assinar_com: ec.EllipticCurvePrivateKey | None = None
        self.recusar: str | None = None
        self.chamadas: list[tuple[str, str]] = []
        self.tokens_recebidos: list[str] = []

    def _conferir(self, token: str, nome: str) -> ec.EllipticCurvePrivateKey:
        self.tokens_recebidos.append(token)
        if self.recusar:
            raise CofreIndisponivel(f"HTTP 403 {self.recusar}")
        if token not in self.tokens_aceitos:
            raise CofreIndisponivel("HTTP 401 Unauthorized")
        if nome not in self.chaves:
            raise CofreIndisponivel("HTTP 404 KeyNotFound")
        return self.chaves[nome]

    def chave(self, token: str, nome: str) -> ChaveDoCofre:
        privada = self._conferir(token, nome)
        self.chamadas.append(("chave", nome))
        return ChaveDoCofre(nome=nome, versao="0123456789abcdef0123456789abcdef",
                            chave_publica=confianca.pem_da_chave(privada.public_key()))

    def assinar(self, token: str, chave: ChaveDoCofre, digest_b64url: str) -> str:
        privada = self._conferir(token, chave.nome)
        self.chamadas.append(("assinar", chave.nome))
        return confianca.assinar_digest(self.assinar_com or privada, confianca.decodificar_b64url(digest_b64url))

    def trocar_chave(self, nome: str, privada: ec.EllipticCurvePrivateKey) -> Any:
        anterior = self.chaves[nome]
        self.chaves[nome] = privada
        return anterior
