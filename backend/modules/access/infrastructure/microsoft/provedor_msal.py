"""Provedor real do login Microsoft (27/11/2026): MSAL Python, ``ConfidentialClientApplication``.

- Autoridade de um locatário só: ``https://login.microsoftonline.com/<tenant>``.
- Login: escopos ``openid profile email`` (o MSAL põe ``openid`` e ``profile`` sozinho; ``offline_access``
  fica de fora: o Portal não quer refresh token).
- Publicação assinada (outro registro de aplicativo): escopo ``https://vault.azure.net/user_impersonation``
  (+ ``openid profile``) e ``prompt=login`` sempre: a senha e o MFA são pedidos de novo a cada vez.
  ``concluir_com_token`` devolve o access token do Key Vault junto, só para a requisição do retorno.
- ``initiate_auth_code_flow`` gera o nonce e o PKCE (S256); ``acquire_token_by_auth_code_flow``
  troca o código com o verificador e confere o state e o nonce do id_token.
- Um aplicativo MSAL novo, com cache próprio, a cada chamada: nenhum token fica guardado depois da
  requisição. Do resultado saem só tid, oid, nome e e-mail (e, na publicação, o access token).
- Erro nunca leva a mensagem do MSAL adiante (ela pode citar nonce ou id_token): só o tipo.
"""

from __future__ import annotations

import logging
from typing import Any

from modules.access.application.login_microsoft import (
    AcessoDelegado,
    IdentidadeMicrosoft,
    PedidoAoProvedor,
    ProvedorIndisponivel,
)

ESCOPOS = ["email"]  # + openid e profile, que o MSAL acrescenta
ESCOPOS_DA_PUBLICACAO = ["https://vault.azure.net/user_impersonation"]  # idem
AUTORIDADE = "https://login.microsoftonline.com/{tenant}"
TEMPO_LIMITE_S = 15

log = logging.getLogger(__name__)
logging.getLogger("msal").setLevel(logging.WARNING)  # o MSAL em DEBUG escreve detalhes da troca


class ProvedorMsal:
    def __init__(self, tenant_id: str, client_id: str, client_secret: str, http_client: Any = None, *,
                 escopos: list[str] | None = None, pedir_login_sempre: bool = False) -> None:
        self._tenant_id = tenant_id
        self._client_id = client_id
        self._client_secret = client_secret
        self._http_client = http_client  # só nos testes: um HTTP falso no lugar da Microsoft
        self._escopos = list(escopos or ESCOPOS)
        self._pedir_login_sempre = pedir_login_sempre

    def __repr__(self) -> str:  # nunca mostra o segredo
        return f"ProvedorMsal(tenant_id={self._tenant_id!r}, client_id={self._client_id!r})"

    def _aplicativo(self) -> Any:
        import msal

        return msal.ConfidentialClientApplication(
            self._client_id, client_credential=self._client_secret, authority=AUTORIDADE.format(tenant=self._tenant_id),
            token_cache=msal.TokenCache(), exclude_scopes=["offline_access"], timeout=TEMPO_LIMITE_S,
            **({"http_client": self._http_client} if self._http_client is not None else {}))

    def iniciar(self, redirect_uri: str, state: str, escolher_conta: bool = False) -> PedidoAoProvedor:
        prompt = "login" if self._pedir_login_sempre else ("select_account" if escolher_conta else None)
        try:
            fluxo = self._aplicativo().initiate_auth_code_flow(
                self._escopos, redirect_uri=redirect_uri, state=state, prompt=prompt)
        except Exception as exc:  # noqa: BLE001 - rede, autoridade inválida...: só o tipo vai adiante
            log.warning("login Microsoft: não deu para montar o pedido (%s)", type(exc).__name__)
            raise ProvedorIndisponivel(type(exc).__name__) from None
        return PedidoAoProvedor(url=fluxo["auth_uri"], nonce=fluxo["nonce"], code_verifier=fluxo["code_verifier"])

    def concluir(self, redirect_uri: str, state: str, nonce: str, code_verifier: str,
                 resposta: dict[str, str]) -> IdentidadeMicrosoft:
        return self._trocar(redirect_uri, state, nonce, code_verifier, resposta, com_token=False).identidade

    def concluir_com_token(self, redirect_uri: str, state: str, nonce: str, code_verifier: str,
                           resposta: dict[str, str]) -> AcessoDelegado:
        return self._trocar(redirect_uri, state, nonce, code_verifier, resposta, com_token=True)

    def _trocar(self, redirect_uri: str, state: str, nonce: str, code_verifier: str, resposta: dict[str, str], *,
                com_token: bool) -> AcessoDelegado:
        fluxo = {"state": state, "redirect_uri": redirect_uri, "scope": self._escopos + ["openid", "profile"],
                 "code_verifier": code_verifier, "nonce": nonce, "claims_challenge": None}
        try:
            resultado = self._aplicativo().acquire_token_by_auth_code_flow(fluxo, dict(resposta))
        except Exception as exc:  # noqa: BLE001 - state/nonce que não conferem, rede...: só o tipo
            log.warning("login Microsoft: a troca do código falhou (%s)", type(exc).__name__)
            raise ProvedorIndisponivel(type(exc).__name__) from None
        if not isinstance(resultado, dict) or "error" in resultado:
            erro = str(resultado.get("error") if isinstance(resultado, dict) else "resposta_invalida")[:60]
            log.warning("login Microsoft: a Microsoft recusou (%s)", erro)
            raise ProvedorIndisponivel(erro)
        claims = resultado.get("id_token_claims") or {}
        token = str(resultado.get("access_token") or "") if com_token else ""
        del resultado  # os outros tokens ficam fora do alcance a partir daqui
        tid, oid = claims.get("tid"), claims.get("oid")
        if not tid or not oid:
            raise ProvedorIndisponivel("id_token_sem_tid_ou_oid")
        if com_token and not token:
            raise ProvedorIndisponivel("sem_access_token")
        email = claims.get("email") or claims.get("preferred_username")
        identidade = IdentidadeMicrosoft(tenant_id=str(tid), object_id=str(oid), nome=claims.get("name"), email=email,
                                         upn=claims.get("preferred_username"))
        return AcessoDelegado(identidade=identidade, token=token)
