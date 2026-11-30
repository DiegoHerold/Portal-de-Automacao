"""Regras do login com conta Microsoft (27/11/2026) sem banco e sem rede: destino só interno, limite
por origem, o adaptador do MSAL (com um ``msal`` falso) e o log de acesso sem ``code``/``state``."""

from __future__ import annotations

import logging
import sys
from types import SimpleNamespace

import pytest

from modules.access.application.login_microsoft import (
    DestinoInvalido,
    LimitePorOrigem,
    ProvedorIndisponivel,
    destino_interno,
)

SEGREDO = "segredo-do-aplicativo-0123456789"
TENANT = "11111111-2222-3333-4444-555555555555"


@pytest.mark.parametrize("destino", ["/dashboard", "/settings#conta", "/historico?pagina=2&busca=folha", "/automations/12",
                                     "/users", "/pendencias/abc-1"])
def test_destino_de_tela_do_portal_passa(destino: str) -> None:
    assert destino_interno(destino) == destino


@pytest.mark.parametrize("destino", ["https://evil.example/", "//evil.example", "/\\evil.example", "javascript:alert(1)",
                                     "evil.example/dashboard", "/nao-existe", "/login", "/dashboard?x=<script>",
                                     "/dashboard#x y", "/" + "a" * 600, "/settings/../../x"])
def test_destino_fora_do_portal_e_recusado(destino: str) -> None:
    with pytest.raises(DestinoInvalido):
        destino_interno(destino)


def test_sem_destino_e_none() -> None:
    assert destino_interno(None) is None and destino_interno("  ") is None


def test_limite_por_origem_janela_deslizante() -> None:
    agora = [0.0]
    limite = LimitePorOrigem(3, 60, relogio=lambda: agora[0])
    assert [limite.permitir("inicio:10.0.0.1") for _ in range(4)] == [True, True, True, False]
    assert limite.permitir("inicio:10.0.0.2")  # outro IP tem a conta dele
    agora[0] = 59.9
    assert not limite.permitir("inicio:10.0.0.1")
    agora[0] = 60.1
    assert limite.permitir("inicio:10.0.0.1")
    limite.esquecer()
    assert [limite.permitir("inicio:10.0.0.1") for _ in range(3)] == [True, True, True]


def test_limite_por_origem_nao_cresce_sem_fim() -> None:
    agora = [0.0]
    limite = LimitePorOrigem(1, 60, relogio=lambda: agora[0])
    limite.MAXIMO_DE_CHAVES = 10
    for i in range(25):
        agora[0] = float(i)
        assert limite.permitir(f"troca:10.0.0.{i}")
    assert len(limite._vezes) <= 10


class _MsalFalso:
    """O pedaço do ``msal`` que o adaptador usa, sem rede."""

    def __init__(self, resultado=None, erro: Exception | None = None) -> None:
        self.criados: list[dict] = []
        self.pedidos: list[tuple] = []
        self.trocas: list[tuple] = []
        self.resultado = resultado
        self.erro = erro
        falso = self

        class TokenCache:
            pass

        class ConfidentialClientApplication:
            def __init__(self, client_id, **kwargs) -> None:
                falso.criados.append({"client_id": client_id, **kwargs})

            def initiate_auth_code_flow(self, scopes, **kwargs):
                if falso.erro:
                    raise falso.erro
                falso.pedidos.append((scopes, kwargs))
                return {"auth_uri": "https://login.microsoftonline.com/x/oauth2/v2.0/authorize?state=" + kwargs["state"],
                        "state": kwargs["state"], "nonce": "nonce-1", "code_verifier": "verificador-1", "scope": scopes,
                        "redirect_uri": kwargs["redirect_uri"], "claims_challenge": None}

            def acquire_token_by_auth_code_flow(self, fluxo, resposta):
                falso.trocas.append((fluxo, resposta))
                if falso.erro:
                    raise falso.erro
                return falso.resultado

        self.TokenCache = TokenCache
        self.ConfidentialClientApplication = ConfidentialClientApplication


def _provedor(monkeypatch, falso: _MsalFalso):
    from modules.access.infrastructure.microsoft.provedor_msal import ProvedorMsal

    monkeypatch.setitem(sys.modules, "msal", falso)
    return ProvedorMsal(TENANT, "app-id", SEGREDO)


def test_msal_locatario_unico_pkce_e_sem_refresh_token(monkeypatch) -> None:
    falso = _MsalFalso(resultado={"access_token": "AT-segredo", "id_token": "IDT-segredo", "token_type": "Bearer",
                                  "id_token_claims": {"tid": TENANT, "oid": "aaaaaaaa-0000-0000-0000-000000000001",
                                                      "name": "Ana", "preferred_username": "ana@biason.net", "nonce": "x"}})
    provedor = _provedor(monkeypatch, falso)
    assert SEGREDO not in repr(provedor)

    pedido = provedor.iniciar("https://portal:8000/api/v1/auth/microsoft/retorno", "state-1", escolher_conta=True)
    assert (pedido.nonce, pedido.code_verifier) == ("nonce-1", "verificador-1")
    escopos, argumentos = falso.pedidos[0]
    assert escopos == ["email"] and argumentos == {"redirect_uri": "https://portal:8000/api/v1/auth/microsoft/retorno",
                                                    "state": "state-1", "prompt": "select_account"}
    criado = falso.criados[0]
    assert criado["authority"] == f"https://login.microsoftonline.com/{TENANT}" and criado["client_credential"] == SEGREDO
    assert criado["exclude_scopes"] == ["offline_access"] and isinstance(criado["token_cache"], falso.TokenCache)

    identidade = provedor.concluir("https://portal:8000/api/v1/auth/microsoft/retorno", "state-1", "nonce-1", "verificador-1",
                                   {"code": "codigo-ms", "state": "state-1"})
    assert identidade.tenant_id == TENANT and identidade.object_id.endswith("0001") and identidade.email == "ana@biason.net"
    assert "AT-segredo" not in repr(identidade) and "IDT-segredo" not in repr(identidade)
    fluxo, resposta = falso.trocas[0]
    assert fluxo["code_verifier"] == "verificador-1" and fluxo["nonce"] == "nonce-1" and fluxo["state"] == "state-1"
    assert resposta == {"code": "codigo-ms", "state": "state-1"}
    assert len(falso.criados) == 2  # um aplicativo (e um cache) novo por chamada: nada de token guardado


@pytest.mark.parametrize("resultado,erro", [
    ({"error": "invalid_grant", "error_description": "AADSTS... codigo-ms"}, None),
    ({"id_token_claims": {"tid": TENANT}}, None),  # sem oid
    (None, RuntimeError('The nonce in id token ("nonce-vazado") should match')),
    (None, ValueError("state mismatch: state-1 vs outro")),
])
def test_msal_falha_vira_provedor_indisponivel_sem_detalhe(monkeypatch, caplog, resultado, erro) -> None:
    caplog.set_level(logging.DEBUG)
    provedor = _provedor(monkeypatch, _MsalFalso(resultado=resultado, erro=erro))
    with pytest.raises(ProvedorIndisponivel) as falha:
        provedor.concluir("https://portal/retorno", "state-1", "nonce-1", "verificador-1", {"code": "codigo-ms", "state": "state-1"})
    texto = str(falha.value) + " ".join(r.getMessage() for r in caplog.records)
    for vazado in ("nonce-vazado", "codigo-ms", "verificador-1", "AADSTS", SEGREDO):
        assert vazado not in texto
    # A exceção original (com a mensagem do MSAL) não vai junto.
    assert falha.value.__cause__ is None and (falha.value.__context__ is None or falha.value.__suppress_context__)


def test_msal_fora_do_ar_no_inicio(monkeypatch) -> None:
    provedor = _provedor(monkeypatch, _MsalFalso(erro=ConnectionError(f"https://x?secret={SEGREDO}")))
    with pytest.raises(ProvedorIndisponivel) as falha:
        provedor.iniciar("https://portal/retorno", "state-1")
    assert SEGREDO not in str(falha.value)


class _HttpFalso:
    """No lugar da rede para o MSAL de verdade: a configuração OIDC do locatário e o endpoint de token."""

    def __init__(self, oid: str) -> None:
        self.oid = oid
        self.urls: list[str] = []
        self.postado: dict | None = None
        self.nonce_pedido: str | None = None
        self.tenant_no_token = TENANT

    class Resposta:
        def __init__(self, corpo: dict) -> None:
            import json

            self.status_code, self.text, self.headers = 200, json.dumps(corpo), {"content-type": "application/json"}

        def raise_for_status(self) -> None:
            return None

    def get(self, url, **_kwargs):
        self.urls.append(url)
        assert "openid-configuration" in url, url
        base = f"https://login.microsoftonline.com/{TENANT}"
        return self.Resposta({"authorization_endpoint": f"{base}/oauth2/v2.0/authorize", "token_endpoint": f"{base}/oauth2/v2.0/token",
                              "issuer": f"{base}/v2.0", "device_authorization_endpoint": f"{base}/oauth2/v2.0/devicecode"})

    def post(self, url, data=None, **_kwargs):
        import base64
        import json
        import time

        self.urls.append(url)
        self.postado = dict(data or {})

        def b64(obj: dict) -> str:
            return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

        agora = int(time.time())
        claims = {"aud": "app-id", "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "iat": agora, "nbf": agora,
                  "exp": agora + 3600, "tid": self.tenant_no_token, "oid": self.oid, "nonce": self.nonce_pedido,
                  "name": "Ana Lima", "preferred_username": "ana.lima@biason.net", "sub": "sub-1"}
        return self.Resposta({"token_type": "Bearer", "scope": "email openid profile", "expires_in": 3600,
                              "access_token": "AT-que-o-portal-joga-fora", "id_token": f"{b64({'alg': 'none'})}.{b64(claims)}.assinatura",
                              "client_info": b64({"uid": self.oid, "utid": TENANT})})


def test_msal_de_verdade_com_http_falso_pkce_s256_nonce_e_escopos() -> None:
    """O MSAL real (sem rede): o pedido leva PKCE S256, state e nonce, sem offline_access; a troca
    manda o verificador e o segredo só ao endpoint de token, e o nonce do id_token é conferido."""
    import base64
    import hashlib
    from urllib.parse import parse_qs, urlparse

    from modules.access.infrastructure.microsoft.provedor_msal import ProvedorMsal

    http = _HttpFalso("aaaaaaaa-0000-0000-0000-000000000009")
    provedor = ProvedorMsal(TENANT, "app-id", SEGREDO, http_client=http)
    retorno = "https://portal.biason.net:8000/api/v1/auth/microsoft/retorno"
    pedido = provedor.iniciar(retorno, "state-de-teste-123")
    url = urlparse(pedido.url)
    consulta = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/authorize"
    assert consulta["state"] == "state-de-teste-123" and consulta["redirect_uri"] == retorno and consulta["response_type"] == "code"
    assert set(consulta["scope"].split()) == {"email", "openid", "profile"}  # sem offline_access
    desafio = base64.urlsafe_b64encode(hashlib.sha256(pedido.code_verifier.encode()).digest()).rstrip(b"=").decode()
    assert consulta["code_challenge_method"] == "S256" and consulta["code_challenge"] == desafio
    assert pedido.code_verifier not in pedido.url and SEGREDO not in pedido.url and "prompt" not in consulta

    http.nonce_pedido = consulta["nonce"]
    identidade = provedor.concluir(retorno, "state-de-teste-123", pedido.nonce, pedido.code_verifier,
                                   {"code": "codigo-da-microsoft", "state": "state-de-teste-123"})
    assert (identidade.tenant_id, identidade.object_id, identidade.email) == (TENANT, http.oid, "ana.lima@biason.net")
    assert http.postado["code_verifier"] == pedido.code_verifier and http.postado["code"] == "codigo-da-microsoft"
    assert http.postado["grant_type"] == "authorization_code" and http.postado["redirect_uri"] == retorno
    assert all(u.startswith(f"https://login.microsoftonline.com/{TENANT}/") for u in http.urls), http.urls

    # nonce trocado (resposta de outro login): recusa
    http.nonce_pedido = "outro-nonce"
    with pytest.raises(ProvedorIndisponivel):
        provedor.concluir(retorno, "state-de-teste-123", pedido.nonce, pedido.code_verifier,
                          {"code": "codigo-da-microsoft", "state": "state-de-teste-123"})
    # state que não confere com o fluxo: recusa antes de chamar o endpoint de token
    http.postado = None
    with pytest.raises(ProvedorIndisponivel):
        provedor.concluir(retorno, "state-de-teste-123", pedido.nonce, pedido.code_verifier, {"code": "c", "state": "outro"})
    assert http.postado is None


def test_log_de_acesso_nao_guarda_code_nem_state_do_retorno() -> None:
    from infrastructure.logging import SemConsultaNoLogDeAcesso

    filtro = SemConsultaNoLogDeAcesso()
    registro = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                 ("10.0.0.1:5000", "GET", "/api/v1/auth/microsoft/retorno?code=M.abc&state=xyz", "1.1", 303), None)
    assert filtro.filter(registro)
    assert "M.abc" not in registro.getMessage() and "xyz" not in registro.getMessage()
    assert "/api/v1/auth/microsoft/retorno?(omitido)" in registro.getMessage()
    outro = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                              ("10.0.0.1:5000", "GET", "/api/v1/historico?pagina=2", "1.1", 200), None)
    filtro.filter(outro)
    assert "/api/v1/historico?pagina=2" in outro.getMessage()


def test_config_fabrica_o_provedor_real_sem_mostrar_o_segredo() -> None:
    from pydantic import SecretStr

    from modules.access.infrastructure.microsoft import ProvedorMsal, montar_provedor

    provedor = montar_provedor(SimpleNamespace(microsoft_tenant_id=f" {TENANT} ", microsoft_login_client_id="app ",
                                               microsoft_login_client_secret=SecretStr(f"{SEGREDO}\n")))
    assert isinstance(provedor, ProvedorMsal) and SEGREDO not in repr(provedor)
