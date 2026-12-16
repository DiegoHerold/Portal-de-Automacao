"""Conectar o GitHub pelo código em github.com/login/device (04/12/2026).

GitHub simulado por ``httpx.MockTransport`` (no device flow e no cliente da API): nenhum teste fala
com o github.com. Confere que o device_code nunca sai do servidor e que o token fica cifrado.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import text

from infrastructure.config import get_settings
from infrastructure.github import client as github_client
from infrastructure.github import device

CLIENT_ID = "Ov23liTESTE12345"
DEVICE_CODE = "dc-segredo-do-servidor"
TOKEN = "gho_token_da_pessoa_123"


class GithubSimulado:
    def __init__(self) -> None:
        self.respostas_da_troca: list[dict] = []
        self.chamadas: list[str] = []

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.chamadas.append(f"{pedido.method} {pedido.url.path}")
        if pedido.url.path == "/login/device/code":
            form = parse_qs(pedido.content.decode())
            if form.get("client_id") != [CLIENT_ID]:
                return httpx.Response(404, text="Not Found")
            assert form["scope"] == ["repo read:org"]
            return httpx.Response(200, json={"device_code": DEVICE_CODE, "user_code": "ABCD-1234", "expires_in": 900,
                                             "verification_uri": "https://github.com/login/device", "interval": 5})
        if pedido.url.path == "/login/oauth/access_token":
            form = parse_qs(pedido.content.decode())
            assert form["device_code"] == [DEVICE_CODE] and form["client_id"] == [CLIENT_ID]
            assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:device_code"]
            return httpx.Response(200, json=self.respostas_da_troca.pop(0))
        if pedido.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if pedido.url.path == "/user":
            return httpx.Response(200, json={"login": "biason-ti", "type": "User", "id": 42})
        if pedido.url.path == "/user/repos":
            assert "organization_member" in pedido.url.params["affiliation"]
            return httpx.Response(200, json=[{"id": 7, "owner": {"login": "biason"}, "name": "automacoes",
                                              "full_name": "biason/automacoes", "default_branch": "main", "private": True}])
        if pedido.url.path == "/repos/biason/automacoes/branches":
            return httpx.Response(200, json=[{"name": "main"}, {"name": "dev"}])
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch):
    simulado = GithubSimulado()
    transporte = httpx.MockTransport(simulado)
    monkeypatch.setattr(device, "TRANSPORTE", transporte)
    monkeypatch.setattr(github_client, "TRANSPORTE", transporte)
    monkeypatch.delenv("GITHUB_OAUTH_CLIENT_ID", raising=False)
    get_settings.cache_clear()
    yield simulado
    get_settings.cache_clear()


def _liberar(sessao, fluxo_id: str) -> None:
    """Como se o intervalo do GitHub já tivesse passado."""
    sessao.execute(text("UPDATE github_device_flows SET last_checked_at = NULL WHERE id = :i"), {"i": fluxo_id})
    sessao.commit()


def test_client_id_colado_na_tela_e_o_do_servidor_vale_mais(cliente, github, monkeypatch) -> None:
    r = cliente.put("/api/v1/integrations/github/oauth", json={"client_id": "nao serve!"})
    assert r.status_code == 422
    r = cliente.put("/api/v1/integrations/github/oauth", json={"client_id": f"  {CLIENT_ID} "})
    assert r.status_code == 200 and r.json() == {"configurado": True, "origem": "portal", "client_id": CLIENT_ID}
    assert cliente.get("/api/v1/integrations/github/oauth").json()["origem"] == "portal"

    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "Ov23liDOSERVIDOR")
    get_settings.cache_clear()
    assert cliente.get("/api/v1/integrations/github/oauth").json() == {
        "configurado": True, "origem": "servidor", "client_id": "Ov23liDOSERVIDOR"}
    assert cliente.put("/api/v1/integrations/github/oauth", json={"client_id": CLIENT_ID}).status_code == 409


def test_conecta_pelo_codigo_e_lista_os_repositorios(cliente, github, sessao) -> None:
    assert cliente.put("/api/v1/integrations/github/oauth", json={"client_id": CLIENT_ID}).status_code == 200
    r = cliente.post("/api/v1/integrations/github/device/inicio")
    assert r.status_code == 200, r.text
    inicio = r.json()
    assert inicio["user_code"] == "ABCD-1234" and inicio["verification_uri"] == "https://github.com/login/device"
    assert inicio["interval"] == 5 and DEVICE_CODE not in r.text
    fluxo = inicio["id"]
    (guardado,) = sessao.execute(text("SELECT device_code_encrypted FROM github_device_flows WHERE id = :i"), {"i": fluxo}).one()
    assert DEVICE_CODE not in guardado

    conferir = f"/api/v1/integrations/github/device/{fluxo}/conferir"
    github.respostas_da_troca = [{"error": "authorization_pending"}, {"error": "slow_down", "interval": 10},
                                 {"access_token": TOKEN, "token_type": "bearer", "scope": "read:org,repo"}]
    assert cliente.post(conferir).json() == {"situacao": "aguardando", "interval": 5}
    trocas = github.chamadas.count("POST /login/oauth/access_token")
    assert cliente.post(conferir).json()["situacao"] == "aguardando"  # antes do intervalo: nem pergunta ao GitHub
    assert github.chamadas.count("POST /login/oauth/access_token") == trocas
    _liberar(sessao, fluxo)
    assert cliente.post(conferir).json() == {"situacao": "aguardando", "interval": 10}
    _liberar(sessao, fluxo)
    r = cliente.post(conferir)
    assert r.json() == {"situacao": "conectado", "interval": 10, "conta": "biason-ti"}
    assert TOKEN not in r.text
    assert cliente.post(conferir).json()["situacao"] == "conectado"  # de novo: a mesma resposta, sem GitHub

    contas = cliente.get("/api/v1/integrations/github").json()
    # A mais nova da conta: outros testes no mesmo banco deixam conexões por token da mesma conta.
    conta = max((c for c in contas if c["account_login"] == "biason-ti"), key=lambda c: c["id"])
    assert conta["auth_kind"] == "oauth" and conta["installation_id"] is None and TOKEN not in json.dumps(contas)
    sessao.expire_all()
    (cifrado,) = sessao.execute(text("SELECT access_token_encrypted FROM github_integrations WHERE id = :i"),
                                {"i": conta["id"]}).one()
    assert cifrado and TOKEN not in cifrado

    repos = cliente.get(f"/api/v1/integrations/github/{conta['id']}/repositories")
    assert repos.status_code == 200, repos.text
    assert [x["full_name"] for x in repos.json()] == ["biason/automacoes"]
    ramos = cliente.get(f"/api/v1/integrations/github/{conta['id']}/repositories/biason/automacoes/branches")
    assert ramos.json() == ["main", "dev"]

    # A mesma conta de novo: troca o token, não duplica (conta antes e depois: o banco é o mesmo dos outros testes).
    def da_conta() -> int:
        return [c["account_login"] for c in cliente.get("/api/v1/integrations/github").json()].count("biason-ti")

    antes = da_conta()
    segundo = cliente.post("/api/v1/integrations/github/device/inicio").json()["id"]
    github.respostas_da_troca = [{"access_token": TOKEN, "scope": "repo"}]
    assert cliente.post(f"/api/v1/integrations/github/device/{segundo}/conferir").json()["situacao"] == "conectado"
    assert da_conta() == antes


def test_negado_vencido_e_client_id_errado(cliente, github, sessao) -> None:
    assert cliente.put("/api/v1/integrations/github/oauth", json={"client_id": CLIENT_ID}).status_code == 200
    fluxo = cliente.post("/api/v1/integrations/github/device/inicio").json()["id"]
    github.respostas_da_troca = [{"error": "access_denied"}]
    assert cliente.post(f"/api/v1/integrations/github/device/{fluxo}/conferir").json()["situacao"] == "negado"

    fluxo = cliente.post("/api/v1/integrations/github/device/inicio").json()["id"]
    sessao.execute(text("UPDATE github_device_flows SET expires_at = now() - interval '1 second' WHERE id = :i"), {"i": fluxo})
    sessao.commit()
    assert cliente.post(f"/api/v1/integrations/github/device/{fluxo}/conferir").json()["situacao"] == "vencido"

    assert cliente.post("/api/v1/integrations/github/device/gdf_nao_existe/conferir").status_code == 404

    assert cliente.put("/api/v1/integrations/github/oauth", json={"client_id": "Ov23liERRADO999"}).status_code == 200
    r = cliente.post("/api/v1/integrations/github/device/inicio")
    assert r.status_code == 422 and "Client ID" in r.text, r.text
    assert cliente.put("/api/v1/integrations/github/oauth", json={"client_id": CLIENT_ID}).status_code == 200
