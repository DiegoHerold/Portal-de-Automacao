"""Publicação assinada (27/11/2026) sem banco e sem rede: estados da assinatura, o cliente REST do Key
Vault (``httpx.MockTransport`` no lugar de vault.azure.net), o provedor MSAL da publicação (escopo do Key
Vault, ``prompt=login`` e o access token só para quem pediu), a configuração do ``.env`` e o log de acesso
sem ``code``/``state`` do retorno."""

from __future__ import annotations

import base64
import copy
import json
import logging
import sys

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from modules.catalog.application.publicacao import ChaveDoCofre, CofreIndisponivel
from modules.catalog.domain import publicacao as dominio
from modules.catalog.infrastructure.publicacao.key_vault import KeyVaultRest, chave_publica_da_jwk
from modules.shared.infrastructure import confianca

COFRE = "https://cofre-teste.vault.azure.net"
TOKEN = "eyJ0eXAi.token-do-key-vault-NUNCA-em-log"
TENANT = "11111111-2222-3333-4444-555555555555"
SEGREDO = "segredo-do-aplicativo-de-publicacao-0123456789"


def _b64(n: int) -> str:
    return base64.urlsafe_b64encode(n.to_bytes(32, "big")).rstrip(b"=").decode()


def _jwk(privada: ec.EllipticCurvePrivateKey, nome: str = "conteudo", versao: str = "abc123", kty: str = "EC-HSM") -> dict:
    numeros = privada.public_key().public_numbers()
    return {"kid": f"{COFRE}/keys/{nome}/{versao}", "kty": kty, "crv": "P-256", "x": _b64(numeros.x), "y": _b64(numeros.y),
            "key_ops": ["sign", "verify"]}


@pytest.mark.parametrize("externa,tem_pacote,assinada,exigida,estado", [
    (False, True, False, True, dominio.AGUARDANDO),
    (False, True, False, False, dominio.SEM_ASSINATURA),
    (False, True, True, False, dominio.ASSINADA),
    (True, False, False, True, dominio.NAO_SE_APLICA),
    (False, False, False, True, dominio.NAO_SE_APLICA),
])
def test_estado_da_assinatura(externa, tem_pacote, assinada, exigida, estado) -> None:
    assert dominio.estado_da_assinatura(externa=externa, tem_pacote=tem_pacote, assinada=assinada, exigida=exigida) == estado


def test_so_assina_o_que_tem_pacote_e_nao_esta_bloqueado() -> None:
    assert dominio.pode_assinar(dominio.AGUARDANDO, "draft") and dominio.pode_assinar(dominio.SEM_ASSINATURA, "published")
    assert not dominio.pode_assinar(dominio.ASSINADA, "published")
    assert not dominio.pode_assinar(dominio.NAO_SE_APLICA, "published")
    assert not dominio.pode_assinar(dominio.AGUARDANDO, "blocked") and not dominio.pode_assinar(dominio.AGUARDANDO, "deprecated")


def _manifesto_da_versao(entrypoint: dict, modo: str = "tela") -> dict:
    from modules.catalog.domain.manifest import parse_automation_manifest

    manifesto, resultado = parse_automation_manifest(json.dumps({
        "schema_version": "1.0", "automation": {"id": "dominio.teste", "name": "Teste", "version": "1.0.0"},
        "runtime": {"id": "python-desktop", "version": "3.12"}, "entrypoint": entrypoint, "execution": {"mode": modo}}))
    assert resultado.is_valid, resultado.errors
    return manifesto.normalized


@pytest.mark.parametrize("entrypoint,modo,entrada", [
    ({"type": "python-module", "module": "dominio_folha.cli"}, "tela", {"modo": "tela", "tipo": "python-module", "modulo": "dominio_folha.cli"}),
    ({"type": "python-function", "module": "automacao.main", "function": "rodar"}, "segundo_plano",
     {"modo": "segundo_plano", "tipo": "python-function", "modulo": "automacao.main", "funcao": "rodar"}),
    ({"type": "python-function", "module": "automacao.main", "callable": "rodar"}, "background",
     {"modo": "segundo_plano", "tipo": "python-function", "modulo": "automacao.main", "funcao": "rodar"}),
    ({"type": "powershell-script", "path": "scripts/rodar.ps1", "argumentos": ["-Competencia", "2026-11"]}, "navegador",
     {"modo": "navegador", "tipo": "powershell-script", "caminho": "scripts/rodar.ps1", "argumentos": ["-Competencia", "2026-11"]}),
    ({"type": "executable", "path": "bin/robo.exe"}, "interactive", {"modo": "tela", "tipo": "executable", "caminho": "bin/robo.exe"}),
])
def test_entrada_vem_do_automation_yaml(entrypoint, modo, entrada) -> None:
    assert dominio.entrada_da_versao(_manifesto_da_versao(entrypoint, modo)) == entrada


def test_entrada_recusa_o_que_o_agent_nao_roda() -> None:
    with pytest.raises(dominio.EntradaInvalida, match="browser-playwright ainda não roda"):
        dominio.entrada_da_versao(_manifesto_da_versao({"type": "browser-playwright", "module": "a.b"}, "navegador"))
    # Executável sem path: o contrato já recusa na leitura do automation.yaml; e, se chegar aqui, a entrada também.
    with pytest.raises(AssertionError, match="entrypoint.path"):
        _manifesto_da_versao({"type": "executable"})
    sem_caminho = copy.deepcopy(_manifesto_da_versao({"type": "executable", "path": "a.exe"}))
    sem_caminho["entrypoint"].pop("path")
    with pytest.raises(dominio.EntradaInvalida, match="entrypoint.path"):
        dominio.entrada_da_versao(sem_caminho)
    with pytest.raises(dominio.EntradaInvalida, match="lista de textos"):
        dominio.entrada_da_versao(_manifesto_da_versao({"type": "executable", "path": "a.exe", "args": "-x -y"}))
    for vazio in (None, {}, {"entrypoint": {"type": "externa"}, "execution": {"mode": "tela"}},
                  {"entrypoint": {"type": "python-module", "module": "a"}, "execution": {}}):
        with pytest.raises(dominio.EntradaInvalida):
            dominio.entrada_da_versao(vazio)


def test_key_vault_le_a_chave_e_assina_a_mesma_versao_com_api_7_4() -> None:
    privada = ec.generate_private_key(ec.SECP256R1())
    pedidos: list[httpx.Request] = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(pedido)
        if pedido.method == "GET":
            return httpx.Response(200, json={"key": _jwk(privada), "attributes": {"enabled": True}})
        corpo = json.loads(pedido.content)
        resumo = base64.urlsafe_b64decode(corpo["value"] + "=" * (-len(corpo["value"]) % 4))
        return httpx.Response(200, json={"kid": f"{COFRE}/keys/conteudo/abc123", "value": confianca.assinar_digest(privada, resumo)})

    cofre = KeyVaultRest(COFRE + "/", transporte=httpx.MockTransport(responder))
    chave = cofre.chave(TOKEN, "conteudo")
    assert chave == ChaveDoCofre("conteudo", "abc123", confianca.pem_da_chave(privada.public_key()))
    manifesto = {"formato": "biason-release/1", "x": 1}
    assinatura = cofre.assinar(TOKEN, chave, confianca.digest_base64url(manifesto))
    assert confianca.assinatura_confere(chave.chave_publica, manifesto, assinatura)

    leitura, assinar = pedidos
    assert str(leitura.url) == f"{COFRE}/keys/conteudo?api-version=7.4" and leitura.headers["authorization"] == f"Bearer {TOKEN}"
    assert str(assinar.url) == f"{COFRE}/keys/conteudo/abc123/sign?api-version=7.4"  # a versão lida, não a "última"
    assert json.loads(assinar.content) == {"alg": "ES256", "value": confianca.digest_base64url(manifesto)}
    assert TOKEN not in repr(cofre) and TOKEN not in str(assinar.url)


@pytest.mark.parametrize("status,corpo,trecho", [
    (403, {"error": {"code": "Forbidden", "message": f"token {TOKEN} sem permissão"}}, "HTTP 403 Forbidden"),
    (404, {"error": {"code": "KeyNotFound"}}, "HTTP 404 KeyNotFound"),
    (200, {"key": {"kid": "https://outro-cofre.vault.azure.net/keys/conteudo/abc", "kty": "EC", "crv": "P-256"}}, "kid"),
    (200, {"key": {"kid": f"{COFRE}/keys/conteudo/abc", "kty": "RSA", "n": "x", "e": "AQAB"}}, "EC P-256"),
    (200, {"key": {"kid": f"{COFRE}/keys/conteudo/abc", "kty": "EC", "crv": "P-384", "x": "AA", "y": "AA"}}, "EC P-256"),
    (302, {}, "HTTP 302"),
])
def test_key_vault_recusa_vira_cofre_indisponivel_sem_o_token(status, corpo, trecho) -> None:
    cofre = KeyVaultRest(COFRE, transporte=httpx.MockTransport(lambda _: httpx.Response(status, json=corpo,
                                                                                        headers={"location": "https://evil.example"})))
    with pytest.raises(CofreIndisponivel) as falha:
        cofre.chave(TOKEN, "conteudo")
    assert trecho in falha.value.detalhe and TOKEN not in str(falha.value)


def test_key_vault_fora_do_ar_e_nome_invalido() -> None:
    def cair(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"falhou com {TOKEN}")

    with pytest.raises(CofreIndisponivel) as falha:
        KeyVaultRest(COFRE, transporte=httpx.MockTransport(cair)).chave(TOKEN, "conteudo")
    assert TOKEN not in str(falha.value) and falha.value.__cause__ is None
    with pytest.raises(CofreIndisponivel):
        KeyVaultRest(COFRE).chave(TOKEN, "../secrets/x")
    with pytest.raises(ValueError):
        KeyVaultRest("http://cofre.vault.azure.net")


def test_jwk_fora_da_curva_e_recusada() -> None:
    with pytest.raises(CofreIndisponivel):
        chave_publica_da_jwk({"kty": "EC", "crv": "P-256", "x": _b64(1), "y": _b64(2)})
    privada = ec.generate_private_key(ec.SECP256R1())
    assert chave_publica_da_jwk(_jwk(privada, kty="EC")) == confianca.pem_da_chave(privada.public_key())


class _MsalFalso:
    def __init__(self, resultado: dict) -> None:
        self.pedidos: list[tuple] = []
        self.resultado = resultado
        falso = self

        class TokenCache:
            pass

        class ConfidentialClientApplication:
            def __init__(self, client_id, **kwargs) -> None:
                pass

            def initiate_auth_code_flow(self, scopes, **kwargs):
                falso.pedidos.append((scopes, kwargs))
                return {"auth_uri": "https://login.microsoftonline.com/x?state=" + kwargs["state"], "nonce": "n", "code_verifier": "v"}

            def acquire_token_by_auth_code_flow(self, fluxo, resposta):
                falso.pedidos.append(("troca", fluxo["scope"]))
                return falso.resultado

        self.TokenCache = TokenCache
        self.ConfidentialClientApplication = ConfidentialClientApplication


def test_provedor_da_publicacao_pede_o_key_vault_e_login_de_novo(monkeypatch) -> None:
    from pydantic import SecretStr

    from modules.access.infrastructure.microsoft import montar_provedor_de_publicacao
    from types import SimpleNamespace

    falso = _MsalFalso({"access_token": TOKEN, "id_token": "IDT", "id_token_claims": {"tid": TENANT, "oid": "aaaaaaaa-0000-0000-0000-000000000001"}})
    monkeypatch.setitem(sys.modules, "msal", falso)
    provedor = montar_provedor_de_publicacao(SimpleNamespace(
        microsoft_tenant_id=TENANT, microsoft_publicacao_client_id="app-publicacao",
        microsoft_publicacao_client_secret=SecretStr(SEGREDO)))
    assert SEGREDO not in repr(provedor)
    provedor.iniciar("https://portal/api/v1/publicacao/microsoft/retorno", "state-1")
    escopos, argumentos = falso.pedidos[0]
    assert escopos == ["https://vault.azure.net/user_impersonation"] and argumentos["prompt"] == "login"
    acesso = provedor.concluir_com_token("https://portal/retorno", "state-1", "n", "v", {"code": "c", "state": "state-1"})
    assert acesso.token == TOKEN and acesso.identidade.tenant_id == TENANT
    assert TOKEN not in repr(acesso)
    assert falso.pedidos[1] == ("troca", ["https://vault.azure.net/user_impersonation", "openid", "profile"])
    # O login normal continua sem token: ``concluir`` devolve só a identidade.
    assert provedor.concluir("https://portal/retorno", "state-1", "n", "v", {"code": "c", "state": "state-1"}).object_id.endswith("1")


def test_configuracao_desligada_por_padrao_e_so_liga_completa() -> None:
    from infrastructure.config import Settings

    base = {"microsoft_tenant_id": TENANT, "microsoft_publicacao_client_id": "app", "microsoft_publicacao_client_secret": SEGREDO,
            "publicacao_keyvault_url": COFRE, "publicacao_chave_agent": "agent-1", "publicacao_chave_conteudo": "conteudo-1",
            "publicacao_oid_do_publicador": "aaaaaaaa-0000-0000-0000-000000000001"}
    assert Settings(_env_file=None).publicacao_ativa is False
    assert Settings(_env_file=None, **base).publicacao_ativa is True
    for campo, valor, nome in (("publicacao_keyvault_url", "https://evil.example", "PUBLICACAO_KEYVAULT_URL"),
                               ("publicacao_keyvault_url", "http://cofre.vault.azure.net", "PUBLICACAO_KEYVAULT_URL"),
                               ("publicacao_oid_do_publicador", "ana@biason.net", "PUBLICACAO_OID_DO_PUBLICADOR"),
                               ("publicacao_chave_conteudo", "../x", "PUBLICACAO_CHAVE_CONTEUDO"),
                               ("microsoft_publicacao_client_secret", "", "MICROSOFT_PUBLICACAO_CLIENT_SECRET"),
                               ("microsoft_tenant_id", "common", "MICROSOFT_TENANT_ID")):
        s = Settings(_env_file=None, **{**base, campo: valor})
        assert s.publicacao_ativa is False and s.publicacao_faltando == [nome]
    s = Settings(_env_file=None, **base, backend_public_url="https://portal.biason.net/")
    assert s.publicacao_retorno == "https://portal.biason.net/api/v1/publicacao/microsoft/retorno"
    assert SEGREDO not in repr(s) and SEGREDO not in str(s.model_dump())


def test_log_de_acesso_nao_guarda_code_nem_state_do_retorno_da_publicacao() -> None:
    from infrastructure.logging import SemConsultaNoLogDeAcesso

    registro = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                 ("10.0.0.1:5000", "GET", "/api/v1/publicacao/microsoft/retorno?code=M.abc&state=xyz", "1.1", 303), None)
    SemConsultaNoLogDeAcesso().filter(registro)
    assert "M.abc" not in registro.getMessage() and "/publicacao/microsoft/retorno?(omitido)" in registro.getMessage()
