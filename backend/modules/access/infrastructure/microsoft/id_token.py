"""O token de identidade que a janela do Portal Biason traz da Microsoft (Fase 5c, ADR-041).

A janela entra com a conta do Windows (WAM) ou pelo navegador do sistema, pelo registro de aplicativo público
"Portal Biason (Agent)", e entrega ao Portal só o ``id_token``. Aqui ele é conferido por inteiro antes de valer:
assinatura RS256 com as chaves públicas do locatário (``discovery/v2.0/keys``, guardadas por 1 hora e buscadas de novo
quando aparece uma chave nova), emissor do locatário, destinatário = o registro do Agent, validade (``exp``/``nbf``, 2
minutos de folga) e ``tid``/``oid`` presentes. Nada do token vai para log.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx
from jose import JWTError, jwt

from modules.access.application.login_microsoft import IdentidadeMicrosoft

FOLGA_S = 120
CHAVES_VALEM_S = 3600


class IdTokenInvalido(Exception):
    """Token recusado (o motivo é só para a auditoria; a pessoa vê uma mensagem só)."""


def _buscar_chaves(tenant: str) -> dict[str, Any]:
    resposta = httpx.get(f"https://login.microsoftonline.com/{tenant}/discovery/v2.0/keys", timeout=10)
    resposta.raise_for_status()
    return resposta.json()


class ValidadorDeIdToken:
    def __init__(self, tenant: str, client_id: str, buscar_chaves: Callable[[str], dict[str, Any]] = _buscar_chaves,
                 agora: Callable[[], float] = time.time) -> None:
        self.tenant = tenant.strip().lower()
        self.client_id = client_id.strip()
        self.buscar_chaves = buscar_chaves
        self.agora = agora
        self._chaves: dict[str, dict[str, Any]] = {}
        self._buscadas_em = 0.0

    def _chave(self, kid: str) -> dict[str, Any]:
        vencidas = self.agora() - self._buscadas_em > CHAVES_VALEM_S
        if vencidas or kid not in self._chaves:
            try:
                conjunto = self.buscar_chaves(self.tenant)
            except (httpx.HTTPError, ValueError) as exc:
                raise IdTokenInvalido("chaves da Microsoft indisponíveis") from exc
            self._chaves = {str(k.get("kid")): k for k in conjunto.get("keys", []) if isinstance(k, dict) and k.get("kid")}
            self._buscadas_em = self.agora()
        chave = self._chaves.get(kid)
        if chave is None:
            raise IdTokenInvalido("chave do token desconhecida")
        return chave

    def validar(self, id_token: str) -> IdentidadeMicrosoft:
        if not isinstance(id_token, str) or not id_token or len(id_token) > 16_384:
            raise IdTokenInvalido("token ausente ou grande demais")
        try:
            cabecalho = jwt.get_unverified_header(id_token)
        except JWTError as exc:
            raise IdTokenInvalido("token fora do formato") from exc
        if cabecalho.get("alg") != "RS256" or not cabecalho.get("kid"):
            raise IdTokenInvalido("algoritmo ou chave do token não aceitos")
        try:
            claims = jwt.decode(
                id_token, self._chave(str(cabecalho["kid"])), algorithms=["RS256"], audience=self.client_id,
                issuer=f"https://login.microsoftonline.com/{self.tenant}/v2.0",
                options={"leeway": FOLGA_S, "verify_at_hash": False})
        except JWTError as exc:
            raise IdTokenInvalido(f"token recusado: {type(exc).__name__}") from exc
        tid, oid = str(claims.get("tid") or "").lower(), str(claims.get("oid") or "").lower()
        if not tid or not oid:
            raise IdTokenInvalido("token sem tid ou oid")
        return IdentidadeMicrosoft(tenant_id=tid, object_id=oid, nome=claims.get("name"), email=claims.get("email"),
                                   upn=claims.get("preferred_username"))
