"""Microsoft simulada para os testes do login com conta Microsoft (27/11/2026).

Faz o papel do Entra ID atrás da porta ``ProvedorOidc``, sem rede: guarda o pedido (state, nonce,
desafio PKCE S256, URI de retorno), "deixa a pessoa entrar" com o par (tid, oid) que o teste
escolher e, na troca do código, confere o verificador PKCE, o nonce e a URI como a Microsoft
faria. Os tokens que ela "emite" ficam em ``tokens_emitidos`` para o teste conferir que nenhum
deles aparece em resposta, log, auditoria ou banco. Nenhum teste chama login.microsoftonline.com.

Para a publicação assinada (outro registro de aplicativo): ``MicrosoftSimulada(escopo=..., pedir_login_sempre=True)``
pede ``prompt=login`` e ``concluir_com_token`` devolve também o access token (o do Key Vault), que o
Key Vault simulado confere em ``tokens_de_acesso``.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlencode, urlparse

from modules.access.application.login_microsoft import (
    AcessoDelegado,
    IdentidadeMicrosoft,
    PedidoAoProvedor,
    ProvedorIndisponivel,
)

ENDERECO = "https://login.simulado.invalid/oauth2/v2.0/authorize"


def _desafio(verificador: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verificador.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


class MicrosoftSimulada:
    def __init__(self, escopo: str = "email openid profile", pedir_login_sempre: bool = False) -> None:
        self.escopo = escopo
        self.pedir_login_sempre = pedir_login_sempre
        self.tokens_de_acesso: list[str] = []
        self.pedidos: dict[str, dict[str, str]] = {}
        self.codigos: dict[str, dict] = {}
        self.tokens_emitidos: list[str] = []
        self.verificadores: list[str] = []  # só para o teste conferir que nunca vazam
        self.fora_do_ar = False
        self.trocas = 0

    # -- porta ------------------------------------------------------------------------------------
    def iniciar(self, redirect_uri: str, state: str, escolher_conta: bool = False) -> PedidoAoProvedor:
        if self.fora_do_ar:
            raise ProvedorIndisponivel("ConnectionError")
        nonce, verificador = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
        self.verificadores.append(verificador)
        self.pedidos[state] = {"nonce": nonce, "desafio": _desafio(verificador), "redirect_uri": redirect_uri}
        prompt = "login" if self.pedir_login_sempre else ("select_account" if escolher_conta else None)
        consulta = {"client_id": "cliente-simulado", "response_type": "code", "redirect_uri": redirect_uri, "state": state,
                    "scope": self.escopo, "nonce": nonce, "code_challenge": _desafio(verificador),
                    "code_challenge_method": "S256", **({"prompt": prompt} if prompt else {})}
        return PedidoAoProvedor(url=f"{ENDERECO}?{urlencode(consulta)}", nonce=nonce, code_verifier=verificador)

    def concluir(self, redirect_uri: str, state: str, nonce: str, code_verifier: str,
                 resposta: dict[str, str]) -> IdentidadeMicrosoft:
        return self.concluir_com_token(redirect_uri, state, nonce, code_verifier, resposta).identidade

    def concluir_com_token(self, redirect_uri: str, state: str, nonce: str, code_verifier: str,
                           resposta: dict[str, str]) -> AcessoDelegado:
        self.trocas += 1
        if resposta.get("error"):
            raise ProvedorIndisponivel(resposta["error"])
        dados = self.codigos.pop(resposta.get("code") or "", None)  # o código da Microsoft vale uma vez
        pedido = self.pedidos.get(state)
        if dados is None or pedido is None or dados["state"] != state:
            raise ProvedorIndisponivel("invalid_grant")
        if _desafio(code_verifier) != pedido["desafio"] or nonce != pedido["nonce"] or redirect_uri != pedido["redirect_uri"]:
            raise ProvedorIndisponivel("invalid_grant")
        # O que a Microsoft devolveria: tokens que o Portal precisa jogar fora.
        acesso = f"eyJ0eXAi.acesso-simulado-{secrets.token_urlsafe(24)}"
        self.tokens_emitidos += [acesso, f"eyJ0eXAi.id-simulado-{secrets.token_urlsafe(24)}"]
        self.tokens_de_acesso.append(acesso)
        return AcessoDelegado(identidade=dados["identidade"], token=acesso)

    # -- o lado da pessoa na Microsoft --------------------------------------------------------------
    def entrar(self, url: str, tenant_id: str, object_id: str, email: str = "pessoa@biason.net",
               nome: str = "Pessoa Teste", upn: str | None = None) -> dict[str, str]:
        """A pessoa entra na Microsoft: devolve o que vem na URL de retorno (``code`` e ``state``).
        ``upn`` é o ``preferred_username`` (nome de login do Entra); sem ele, nada liga sozinho."""
        state = parse_qs(urlparse(url).query)["state"][0]
        codigo = f"M.simulado.{secrets.token_urlsafe(32)}"
        self.codigos[codigo] = {"state": state, "identidade": IdentidadeMicrosoft(tenant_id, object_id, nome, email, upn)}
        return {"code": codigo, "state": state, "session_state": secrets.token_hex(8)}

    @staticmethod
    def cancelar(url: str) -> dict[str, str]:
        state = parse_qs(urlparse(url).query)["state"][0]
        return {"error": "access_denied", "error_description": "AADSTS65004: User declined to consent.", "state": state}
