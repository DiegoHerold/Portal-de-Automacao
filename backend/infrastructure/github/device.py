"""OAuth device flow do GitHub (04/12/2026): a pessoa digita um código em github.com/login/device.

Só o Client ID (público) de um OAuth App com "Enable Device Flow": sem segredo, sem endereço de
retorno (serve para o Portal na intranet). Referência: docs.github.com, "Authorizing OAuth apps",
seção Device flow.

- ``pedir_codigo``: ``POST {github}/login/device/code`` → device_code, user_code, verification_uri,
  expires_in, interval.
- ``trocar``: ``POST {github}/login/oauth/access_token`` com o device_code → ``{"access_token", "scope"}``
  ou ``{"error": "authorization_pending" | "slow_down" | "expired_token" | "access_denied" | ...}``.
- ``conta``: ``GET {api}/user`` com o token → login e tipo da conta.
"""

from __future__ import annotations

from typing import Any

import httpx

from infrastructure.config import get_settings

ESCOPO = "repo read:org"
GRANT = "urn:ietf:params:oauth:grant-type:device_code"

# Os testes trocam por ``httpx.MockTransport``: nenhum teste fala com o GitHub de verdade.
TRANSPORTE: httpx.BaseTransport | None = None

_MENSAGENS = {
    "device_flow_disabled": "O OAuth App não está com \"Enable Device Flow\" marcado. Marque no GitHub e tente de novo.",
    "incorrect_client_credentials": "O GitHub não reconhece este Client ID. Confira o Client ID do OAuth App.",
    "unauthorized_client": "O GitHub não reconhece este Client ID. Confira o Client ID do OAuth App.",
    "not_found": "O GitHub não reconhece este Client ID. Confira o Client ID do OAuth App.",
}


class GithubDeviceError(Exception):
    def __init__(self, codigo: str, mensagem: str | None = None) -> None:
        super().__init__(mensagem or _MENSAGENS.get(codigo) or f"O GitHub recusou o pedido ({codigo}).")
        self.codigo = codigo


def _http(base_url: str) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=20.0, trust_env=False, transport=TRANSPORTE,
                        headers={"Accept": "application/json", "User-Agent": "portal-automacoes"})


def _json(resposta: httpx.Response) -> dict[str, Any]:
    if resposta.status_code == 404:
        raise GithubDeviceError("not_found")
    try:
        dados = resposta.json()
    except ValueError as exc:
        raise GithubDeviceError("resposta_invalida", f"Resposta inesperada do GitHub ({resposta.status_code}).") from exc
    if not isinstance(dados, dict):
        raise GithubDeviceError("resposta_invalida", f"Resposta inesperada do GitHub ({resposta.status_code}).")
    return dados


def pedir_codigo(client_id: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        with _http(settings.github_web_base_url) as http:
            dados = _json(http.post("/login/device/code", data={"client_id": client_id, "scope": ESCOPO}))
    except httpx.HTTPError as exc:
        raise GithubDeviceError("sem_rede", "O Portal não conseguiu falar com o github.com agora. Tente de novo.") from exc
    if dados.get("error"):
        raise GithubDeviceError(str(dados["error"]))
    for chave in ("device_code", "user_code", "verification_uri", "expires_in"):
        if not dados.get(chave):
            raise GithubDeviceError("resposta_invalida", "Resposta inesperada do GitHub ao pedir o código.")
    return dados


def trocar(client_id: str, device_code: str) -> dict[str, Any]:
    """A resposta do GitHub como veio (com ``error`` enquanto a pessoa não confirma)."""
    settings = get_settings()
    try:
        with _http(settings.github_web_base_url) as http:
            return _json(http.post("/login/oauth/access_token",
                                   data={"client_id": client_id, "device_code": device_code, "grant_type": GRANT}))
    except httpx.HTTPError as exc:
        raise GithubDeviceError("sem_rede", "O Portal não conseguiu falar com o github.com agora. Tente de novo.") from exc


def conta(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        with _http(settings.github_api_base_url) as http:
            resposta = http.get("/user", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    except httpx.HTTPError as exc:
        raise GithubDeviceError("sem_rede", "O Portal não conseguiu falar com o GitHub agora. Tente de novo.") from exc
    if resposta.status_code != 200:
        raise GithubDeviceError("conta", f"O GitHub não devolveu a conta ({resposta.status_code}).")
    dados = _json(resposta)
    if not dados.get("login"):
        raise GithubDeviceError("conta", "O GitHub não devolveu a conta.")
    return dados
