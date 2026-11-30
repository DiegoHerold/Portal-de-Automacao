"""Cliente do Azure Key Vault por REST (``httpx``, sem SDK do Azure), atrás da porta ``CofreDeChaves``.

Só duas chamadas, ``api-version=7.4``, sempre com o access token delegado da conta de publicação (que
chega do retorno da Microsoft e é descartado depois):

- ``GET {cofre}/keys/{nome}``: a chave pública (JWK EC P-256, ``x``/``y`` em base64url) e o ``kid`` com
  a versão. A assinatura usa essa mesma versão (``/keys/{nome}/{versao}/sign``): se a chave for girada
  no meio, não se assina com uma chave que ninguém conferiu.
- ``POST {cofre}/keys/{nome}/{versao}/sign`` ``{"alg": "ES256", "value": <SHA-256 em base64url>}`` →
  ``{"value": <assinatura P1363 em base64url>}``.

Nenhum redirecionamento é seguido. Erro vira ``CofreIndisponivel`` com o status e o código de erro do
Key Vault (``Forbidden``, ``KeyNotFound``...), nunca com o token nem o corpo inteiro.
"""

from __future__ import annotations

import base64
import re
from typing import Any
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from modules.catalog.application.publicacao import ChaveDoCofre, CofreIndisponivel
from modules.shared.infrastructure.confianca import codificar_b64url, pem_da_chave

API_VERSION = "7.4"
TEMPO_LIMITE_S = 15
_NOME = re.compile(r"[0-9A-Za-z-]{1,127}")
_VERSAO = re.compile(r"[0-9A-Za-z]{1,64}")
_B64URL = re.compile(r"[A-Za-z0-9_-]+=*")


def _decodificar(texto: Any, o_que: str) -> bytes:
    if not isinstance(texto, str) or not _B64URL.fullmatch(texto):
        raise CofreIndisponivel(f"{o_que} fora do base64url")
    sem = texto.rstrip("=")
    return base64.urlsafe_b64decode(sem + "=" * (-len(sem) % 4))


def chave_publica_da_jwk(jwk: dict[str, Any]) -> str:
    """PEM SPKI de uma JWK EC P-256 do Key Vault (``kty`` ``EC`` ou ``EC-HSM``)."""
    if jwk.get("kty") not in ("EC", "EC-HSM") or jwk.get("crv") != "P-256":
        raise CofreIndisponivel("a chave do cofre não é EC P-256")
    x, y = _decodificar(jwk.get("x"), "x"), _decodificar(jwk.get("y"), "y")
    if len(x) != 32 or len(y) != 32:
        raise CofreIndisponivel("coordenadas da chave com tamanho errado")
    try:
        numeros = ec.EllipticCurvePublicNumbers(int.from_bytes(x, "big"), int.from_bytes(y, "big"), ec.SECP256R1())
        return pem_da_chave(numeros.public_key())
    except ValueError as exc:
        raise CofreIndisponivel("ponto fora da curva P-256") from exc


class KeyVaultRest:
    def __init__(self, url_do_cofre: str, transporte: httpx.BaseTransport | None = None,
                 tempo_limite_s: float = TEMPO_LIMITE_S) -> None:
        url = urlparse(url_do_cofre.strip())
        if url.scheme != "https" or not url.hostname:
            raise ValueError("PUBLICACAO_KEYVAULT_URL precisa ser https://<cofre>.vault.azure.net")
        self.base = f"https://{url.hostname.lower()}"
        self._transporte = transporte
        self._tempo_limite_s = tempo_limite_s

    def __repr__(self) -> str:
        return f"KeyVaultRest(base={self.base!r})"

    def _pedir(self, metodo: str, caminho: str, token: str, corpo: dict[str, Any] | None = None) -> dict[str, Any]:
        if not token:
            raise CofreIndisponivel("sem token")
        try:
            with httpx.Client(timeout=self._tempo_limite_s, follow_redirects=False,
                              **({"transport": self._transporte} if self._transporte is not None else {})) as cliente:
                resposta = cliente.request(metodo, f"{self.base}{caminho}", params={"api-version": API_VERSION}, json=corpo,
                                           headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise CofreIndisponivel(type(exc).__name__) from None
        if resposta.status_code != 200:
            raise CofreIndisponivel(f"HTTP {resposta.status_code} {_codigo_de_erro(resposta)}".strip())
        try:
            dados = resposta.json()
        except ValueError:
            raise CofreIndisponivel("resposta que não é JSON") from None
        if not isinstance(dados, dict):
            raise CofreIndisponivel("resposta fora do formato")
        return dados

    def chave(self, token: str, nome: str) -> ChaveDoCofre:
        if not _NOME.fullmatch(nome or ""):
            raise CofreIndisponivel("nome de chave inválido")
        dados = self._pedir("GET", f"/keys/{nome}", token)
        jwk = dados.get("key") if isinstance(dados.get("key"), dict) else {}
        kid = urlparse(str(jwk.get("kid") or ""))
        partes = kid.path.strip("/").split("/")
        if (kid.scheme != "https" or f"https://{(kid.hostname or '').lower()}" != self.base or len(partes) != 3
                or partes[0] != "keys" or partes[1].lower() != nome.lower() or not _VERSAO.fullmatch(partes[2])):
            raise CofreIndisponivel("kid da chave fora do cofre configurado")
        return ChaveDoCofre(nome=nome, versao=partes[2], chave_publica=chave_publica_da_jwk(jwk))

    def assinar(self, token: str, chave: ChaveDoCofre, digest_b64url: str) -> str:
        if not _NOME.fullmatch(chave.nome) or not _VERSAO.fullmatch(chave.versao):
            raise CofreIndisponivel("chave inválida")
        dados = self._pedir("POST", f"/keys/{chave.nome}/{chave.versao}/sign", token, {"alg": "ES256", "value": digest_b64url})
        return codificar_b64url(_decodificar(dados.get("value"), "assinatura"))


def _codigo_de_erro(resposta: httpx.Response) -> str:
    try:
        erro = resposta.json().get("error") or {}
        return str(erro.get("code") or "")[:60] if isinstance(erro, dict) else ""
    except (ValueError, AttributeError):
        return ""
