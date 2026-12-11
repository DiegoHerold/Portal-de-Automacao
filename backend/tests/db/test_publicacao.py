"""Publicação assinada pelo Azure Key Vault (Fase 2 do Agent novo, Pacote C2) no PostgreSQL e pela API
real, com a Microsoft e o Key Vault simulados (``tests/db/microsoft_simulado.py``, ``cofre_simulado.py``) e a
raiz de teste (``tests/db/confianca_de_teste.py``): nenhum teste chama a Microsoft nem cria ``raiz.pem``.

- assinar de ponta a ponta: versão aguardando → o que vai ser assinado → login (``prompt=login``, a conta
  do publicador) → Key Vault → conferência local → envelope verificável pela cadeia → versão publicada;
- recusas: conta errada, outro locatário, pedido vencido ou reaproveitado, cofre que assina com outra
  chave, chave do cofre fora da declaração ou do papel errado, cofre sem permissão, quem não publica;
- declaração de chaves: preparar (lê as chaves do cofre), a ferramenta da raiz assina, o upload confere
  contra a raiz; outra raiz, sequência menor, vencida e repetida;
- raiz não criada: nada é publicado;
- o Agent não recebe pacote sem assinatura válida (409 + auditoria, fila e oferta);
- nada de token, segredo, código ou verificador em resposta, log, banco ou auditoria.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import logging
import re
import zipfile
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from sqlalchemy import text

from modules.shared.infrastructure import confianca
from modules.shared.infrastructure.contracts import CONTRACTS_ROOT, validate_document
from tests.db.cofre_simulado import CofreSimulado
from tests.db.confianca_de_teste import (
    AGENT,
    CHAVE_AGENT,
    CHAVE_CONTEUDO,
    CONTEUDO,
    RAIZ,
    RAIZ_PEM,
    declaracao,
    garantir_declaracao,
    gravar_declaracao,
    key_id,
    maior_sequencia,
)
from tests.db.microsoft_simulado import MicrosoftSimulada
from tests.db.semente import automacao, novo
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_times_e_maquinas import _pessoa, com_login

TENANT = "11111111-2222-3333-4444-555555555555"
OUTRO_TENANT = "99999999-8888-7777-6666-555555555555"
PUBLICADOR = "aaaaaaaa-1111-2222-3333-444444444444"
OUTRA_CONTA = "bbbbbbbb-1111-2222-3333-444444444444"
SEGREDO = "segredo-da-publicacao-NUNCA-aparece-0123456789"
COOKIE = "portal_publicacao_fluxo"
RETORNO = "/api/v1/publicacao/microsoft/retorno"
FRONTEND = "https://portal.teste.invalid"
API = "/api/v1/publicacao"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def publicacao(monkeypatch):
    """Publicação configurada, com a Microsoft (registro "Publicação") e o Key Vault simulados."""
    import modules.access.infrastructure.microsoft as fabrica_microsoft
    import modules.catalog.api.publicacao as api
    import modules.catalog.infrastructure.publicacao as fabrica_cofre
    from infrastructure.config import get_settings
    from modules.access.application.login_microsoft import LimitePorOrigem

    for nome, valor in {"MICROSOFT_TENANT_ID": TENANT, "MICROSOFT_PUBLICACAO_CLIENT_ID": "cccccccc-0000-0000-0000-000000000001",
                        "MICROSOFT_PUBLICACAO_CLIENT_SECRET": SEGREDO, "PUBLICACAO_KEYVAULT_URL": "https://cofre-teste.vault.azure.net",
                        "PUBLICACAO_CHAVE_AGENT": CHAVE_AGENT, "PUBLICACAO_CHAVE_CONTEUDO": CHAVE_CONTEUDO,
                        "PUBLICACAO_OID_DO_PUBLICADOR": PUBLICADOR, "BACKEND_PUBLIC_URL": "https://portal.teste.invalid:8000",
                        "FRONTEND_URL": FRONTEND}.items():
        monkeypatch.setenv(nome, valor)
    get_settings.cache_clear()
    microsoft = MicrosoftSimulada(escopo="https://vault.azure.net/user_impersonation openid profile", pedir_login_sempre=True)
    cofre = CofreSimulado(microsoft.tokens_de_acesso)
    monkeypatch.setattr(fabrica_microsoft, "montar_provedor_de_publicacao", lambda settings: microsoft)
    monkeypatch.setattr(fabrica_cofre, "montar_cofre", lambda settings: cofre)
    for grupo in list(api.LIMITES):
        monkeypatch.setitem(api.LIMITES, grupo, LimitePorOrigem(1000, 60))
    yield SimpleNamespace(microsoft=microsoft, cofre=cofre)
    get_settings.cache_clear()


class Navegador:
    """Guarda o cookie do fluxo como o navegador faria, e tudo o que o Portal respondeu."""

    def __init__(self, cliente) -> None:
        self.cliente = cliente
        self.vinculo: str | None = None
        self.respostas: list[str] = []

    def guardar(self, r) -> None:
        self.respostas.append(r.text + " " + " ".join(f"{k}: {v}" for k, v in r.headers.items()))
        return r

    def comecar(self, caminho: str, **kwargs) -> str:
        r = self.guardar(self.cliente.post(caminho, **kwargs))
        assert r.status_code == 200, r.text
        cookie = r.headers["set-cookie"]
        assert "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower(), cookie
        assert f"Path={RETORNO}" in cookie and "Max-Age=600" in cookie, cookie
        self.vinculo = re.match(rf"{COOKIE}=([^;]+)", cookie).group(1)
        url = r.json()["url"]
        consulta = parse_qs(urlparse(url).query)
        assert consulta["prompt"] == ["login"] and consulta["code_challenge_method"] == ["S256"], url
        assert "https://vault.azure.net/user_impersonation" in consulta["scope"][0]
        return url

    def voltar(self, parametros: dict[str, str], vinculo: str | None = "do-navegador") -> str:
        self.cliente.cookies.clear()
        valor = self.vinculo if vinculo == "do-navegador" else vinculo
        r = self.guardar(self.cliente.get(RETORNO, params=parametros, headers={"cookie": f"{COOKIE}={valor}"} if valor else {},
                                          follow_redirects=False))
        assert r.status_code == 303, r.text
        assert r.headers["referrer-policy"] == "no-referrer"
        local = r.headers["location"]
        assert "?" not in local.split("#", 1)[0], local  # resultado só no fragmento, nunca na consulta
        return local


def _fragmento(local: str) -> dict[str, str]:
    return {k: unquote(v) for k, _, v in (p.partition("=") for p in local.split("#", 1)[1].split("&")[1:])}


def _zip(nome: str) -> bytes:
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("automacao/", b"")
        z.writestr("automacao/__main__.py", f"print('{nome}')\n")
        z.writestr("automacao/etapas.py", "# Integração Contábil\n")
    return memoria.getvalue()


def _versao_com_pacote(sessao, *, publicada: bool = False) -> tuple[int, int, str, bytes]:
    """Versão com pacote válido (ZIP de verdade no armazenamento local) e runtime publicado, ainda sem
    assinatura. Devolve (automation_id, version_id, package_id, conteúdo)."""
    from infrastructure.storage import get_package_storage

    automation_id, version_id = automacao(sessao)
    conteudo = _zip(f"versao-{version_id}")
    runtime_id, versao_runtime, objeto, pacote = novo("rtm"), novo("rtv"), novo("obj"), novo("pkg")
    sessao.execute(text("INSERT INTO runtimes (id, key, name, status) VALUES (:i, :k, 'Python desktop', 'published')"),
                   {"i": runtime_id, "k": f"python-desktop-{runtime_id}"})
    sessao.execute(text("INSERT INTO runtime_versions (id, runtime_id, version, operating_system, architecture, status)"
                        " VALUES (:i, :r, '3.12', 'windows', 'x64', 'published')"), {"i": versao_runtime, "r": runtime_id})
    sessao.execute(text("INSERT INTO stored_objects (id, bucket, object_key, content_type, provider, status)"
                        " VALUES (:i, 'local', :k, 'application/zip', 'local', 'available')"), {"i": objeto, "k": f"{objeto}.zip"})
    sessao.execute(text("INSERT INTO automation_packages (id, automation_version_id, stored_object_id, package_format, file_name,"
                        " size_bytes, sha256, status) VALUES (:i, :v, :o, 'zip', 'pacote.zip', :n, :h, :s)"),
                   {"i": pacote, "v": version_id, "o": objeto, "n": len(conteudo), "h": hashlib.sha256(conteudo).hexdigest(),
                    "s": "published" if publicada else "valid"})
    sessao.execute(text("UPDATE automation_versions SET status = :s, package_id = :p, runtime_version_id = :r,"
                        " source_commit_sha = :c WHERE id = :v"),
                   {"s": "published" if publicada else "draft", "p": pacote, "r": versao_runtime, "c": COMMIT, "v": version_id})
    sessao.commit()
    caminho = get_package_storage().open_local_path("local", f"{objeto}.zip")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    return automation_id, version_id, pacote, conteudo


def _estado(cliente, automation_id: int, version_id: int) -> dict:
    r = cliente.get(f"{API}/automacoes/{automation_id}")
    assert r.status_code == 200, r.text
    return r.json()["versoes"][str(version_id)]


def _pedido(cliente, nav: Navegador, version_id: int) -> dict:
    r = nav.guardar(cliente.post(f"{API}/versoes/{version_id}/pedido"))
    assert r.status_code == 201, r.text
    return r.json()


def _assinar(cliente, nav: Navegador, ms: MicrosoftSimulada, version_id: int, *, conta: str = PUBLICADOR,
             tenant: str = TENANT) -> str:
    pedido = _pedido(cliente, nav, version_id)
    url = nav.comecar(f"{API}/versoes/{version_id}/assinar", json={"pedido": pedido["pedido"]})
    return nav.voltar(ms.entrar(url, tenant, conta))


def _linha(sessao, sql: str, **params):
    sessao.expire_all()
    return sessao.execute(text(sql), params).first()


def _auditoria(sessao, acao: str) -> list[dict]:
    sessao.expire_all()
    return [m for (m,) in sessao.execute(text("SELECT metadata FROM audit_events WHERE action = :a ORDER BY occurred_at"), {"a": acao})]


def test_assinar_no_portal_e_enviar_a_duas_maquinas(cliente, sessao, publicacao, monkeypatch) -> None:
    from modules.access.api.dependencies import get_current_user
    from tests.db.test_agent_execucao import _agent_com_sessao

    administrador = cliente.app.dependency_overrides[get_current_user]()
    administrador.email = "admin@portal.local"
    monkeypatch.setitem(cliente.app.dependency_overrides, get_current_user, lambda: administrador)
    garantir_declaracao(sessao)
    _, version_id_base = automacao(sessao)
    categoria = sessao.execute(text(
        "SELECT category_id FROM automations WHERE id = (SELECT automation_id FROM automation_versions WHERE id = :v)"),
        {"v": version_id_base}).scalar_one()
    memoria = io.BytesIO()
    chave = f"preparo-{version_id_base}"
    with zipfile.ZipFile(memoria, "w") as pacote:
        pacote.writestr("automation.yaml", json.dumps({
            "schema_version": 1, "id": chave, "name": chave, "version": "1.0.0",
            "runtime": {"id": "powershell", "version": "5.1.0"},
            "entrypoint": {"type": "powershell-script", "path": "rodar.ps1"},
            "execution": {"mode": "background"},
        }))
        pacote.writestr("rodar.ps1", "Write-Output 'preparada'")
    previa = cliente.post("/api/v1/automations/import/upload", files={"file": ("preparo.zip", memoria.getvalue(), "application/zip")})
    assert previa.status_code == 200 and previa.json()["validation_status"] == "valid", previa.text
    importada = cliente.post(f"/api/v1/automations/import/{previa.json()['staging_id']}/confirm", json={"category_id": categoria})
    assert importada.status_code == 200, importada.text
    versao = importada.json()["id"]
    a, token_a = _agent_com_sessao(cliente, sessao)
    b, token_b = _agent_com_sessao(cliente, sessao)
    c, token_c = _agent_com_sessao(cliente, sessao)
    nav = Navegador(cliente)
    pedido = _pedido(cliente, nav, versao)
    destinos = [a.machine_id, b.machine_id]
    endpoint = f"{API}/versoes/{versao}/assinar"
    recusa = cliente.post(endpoint, json={"pedido": pedido["pedido"], "maquinas": destinos})
    assert recusa.status_code == 422, recusa.text
    url = nav.comecar(endpoint, json={"pedido": pedido["pedido"], "maquinas": destinos, "revisado": True})
    assert _fragmento(nav.voltar(publicacao.microsoft.entrar(url, TENANT, PUBLICADOR)))["maquinas"] == "2"
    vinculos = cliente.get(f"{API}/versoes/{versao}/destinos").json()
    assert {m["id"] for m in vinculos if m["vinculada"]} == set(destinos)
    for token, codigo in ((token_a, 200), (token_b, 200), (token_c, 404)):
        rota = f"/api/v1/agent-gateway/preparos/{chave}/1.0.0"
        headers = {"Authorization": f"Bearer {token}"}
        assert cliente.get(f"{rota}/manifesto", headers=headers).status_code == codigo
        assert cliente.get(f"{rota}/pacote", headers=headers).status_code == codigo
    assert c.machine_id not in destinos


# --------------------------------------------------------------------------------------------- desligada


def test_desligada_por_padrao_o_portal_funciona_igual(cliente, sessao, monkeypatch, request) -> None:
    from infrastructure.config import get_settings

    # Sem depender do .env de quem roda (o de um Portal com o login Microsoft já traz a data do segredo).
    monkeypatch.setenv("MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM", "")
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    automation_id, version_id = automacao(sessao)
    situacao = cliente.get(f"{API}/situacao")
    assert situacao.status_code == 200, situacao.text
    assert situacao.json()["configurada"] is False
    assert set(situacao.json()["faltando"]) >= {"MICROSOFT_PUBLICACAO_CLIENT_ID", "MICROSOFT_PUBLICACAO_CLIENT_SECRET",
                                               "PUBLICACAO_KEYVAULT_URL", "PUBLICACAO_CHAVE_AGENT", "PUBLICACAO_CHAVE_CONTEUDO",
                                               "PUBLICACAO_OID_DO_PUBLICADOR"}
    assert situacao.json()["raiz"]["criada"] is True  # a de teste
    assert situacao.json()["segredos"]["publicacao"] == {"ligado": False, "vence_em": None, "dias_restantes": None,
                                                         "data_invalida": False}
    assert cliente.get(f"{API}/automacoes/{automation_id}").json()["configurada"] is False
    assert cliente.post(f"{API}/versoes/{version_id}/pedido").status_code == 404
    assert cliente.post(f"{API}/versoes/{version_id}/assinar", json={"pedido": "x"}).status_code == 404
    assert cliente.post(f"{API}/declaracao/preparar").status_code == 404
    assert cliente.get(RETORNO, params={"code": "x", "state": "y"}, follow_redirects=False).status_code == 404


def test_vencimento_dos_segredos_do_entra_vem_do_env(cliente, publicacao, monkeypatch) -> None:
    from datetime import date, timedelta

    from infrastructure.config import get_settings

    monkeypatch.setenv("MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM", (date.today() + timedelta(days=20)).isoformat())
    monkeypatch.setenv("MICROSOFT_LOGIN_SEGREDO_VENCE_EM", "30/11/2028")  # fora do formato AAAA-MM-DD
    get_settings.cache_clear()
    segredos = cliente.get(f"{API}/situacao").json()["segredos"]
    assert segredos["publicacao"]["ligado"] is True
    assert segredos["publicacao"]["dias_restantes"] == 20
    assert segredos["login"] == {"ligado": False, "vence_em": None, "dias_restantes": None, "data_invalida": True}

    monkeypatch.setenv("MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM", (date.today() - timedelta(days=3)).isoformat())
    get_settings.cache_clear()
    assert cliente.get(f"{API}/situacao").json()["segredos"]["publicacao"]["dias_restantes"] == -3  # já venceu


# ----------------------------------------------------------------------------------------- ponta a ponta


def test_assinar_e_publicar_de_ponta_a_ponta(cliente, sessao, publicacao, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    sequencia = garantir_declaracao(sessao)
    automation_id, version_id, pacote_id, conteudo = _versao_com_pacote(sessao)
    nav = Navegador(cliente)
    antes = _estado(cliente, automation_id, version_id)
    assert antes["estado"] == "aguardando" and antes["pode_assinar"] is True
    resumo = cliente.get(f"{API}/automacoes/{automation_id}").json()
    assert resumo["configurada"] and resumo["raiz_criada"] and resumo["declaracao_valida"] and resumo["pode_publicar"]

    # O que vai ser assinado, ANTES do login: tipo, chave, versão, commit, pacote e o hash do manifesto.
    previa = _pedido(cliente, nav, version_id)
    manifesto = previa["manifesto"]
    assert (previa["tipo"], previa["versao"], previa["commit"]) == ("automacao", "2.0.0", COMMIT)
    assert previa["pacote"] == {"sha256": hashlib.sha256(conteudo).hexdigest(), "tamanho": len(conteudo)}
    assert previa["arquivos"] == 2 and {a["caminho"] for a in manifesto["arquivos"]} == {"automacao/__main__.py", "automacao/etapas.py"}
    assert previa["hash_do_manifesto"] == confianca.digest(manifesto).hex()
    assert previa["chave_do_cofre"] == CHAVE_CONTEUDO and previa["chaves_declaradas"] == [key_id(CONTEUDO)]
    assert previa["declaracao"] == sequencia and validate_document("release/v1/manifesto.schema.json", manifesto) is None
    agora = datetime.now(UTC)
    assert timedelta(minutes=9) < datetime.fromisoformat(previa["expira_em"].replace("Z", "+00:00")) - agora <= timedelta(minutes=10)

    # Login Microsoft de novo (prompt=login), só do navegador que começou; o pedido vale uma vez.
    url = nav.comecar(f"{API}/versoes/{version_id}/assinar", json={"pedido": previa["pedido"]})
    repetido = cliente.post(f"{API}/versoes/{version_id}/assinar", json={"pedido": previa["pedido"]})
    assert repetido.status_code == 409 and "já foi usado" in repetido.json()["erro"]
    parametros = publicacao.microsoft.entrar(url, TENANT, PUBLICADOR.upper())
    destino = nav.voltar(parametros)
    assert destino == f"{FRONTEND}/automations/{automation_id}#tecnico&assinatura=assinada&versao={version_id}"

    # O cofre recebeu o access token da conta de publicação (e só ele), leu a chave e assinou o digest.
    assert publicacao.cofre.chamadas == [("chave", CHAVE_CONTEUDO), ("assinar", CHAVE_CONTEUDO)]
    assert publicacao.cofre.tokens_recebidos == [publicacao.microsoft.tokens_de_acesso[-1]] * 2

    # Publicada: envelope verificável pela cadeia inteira, assinatura no pacote, auditoria.
    linha = _linha(sessao, "SELECT envelope, key_id, manifesto_sha256, declaracao_sequencia, conta_microsoft_oid FROM catalogo_publicacoes"
                           " WHERE automation_version_id = :v", v=version_id)
    envelope = linha[0]
    vigente = _linha(sessao, "SELECT documento FROM catalogo_declaracoes_de_chaves ORDER BY sequencia DESC LIMIT 1")[0]
    verificado = confianca.verificar_publicacao(envelope, conteudo, declaracao=vigente, raiz=RAIZ_PEM)
    assert verificado.assinado_por == key_id(CONTEUDO) == linha[1] and verificado.digest_hex == linha[2] == previa["hash_do_manifesto"]
    assert envelope["manifesto"] == manifesto and linha[3] == sequencia and linha[4] == PUBLICADOR
    pacote = _linha(sessao, "SELECT signature, signature_algorithm, signing_key_id, status FROM automation_packages WHERE id = :p", p=pacote_id)
    assert tuple(pacote) == (envelope["assinaturas"][0]["assinatura"], "ES256", key_id(CONTEUDO), "published")
    assert _linha(sessao, "SELECT status FROM automation_versions WHERE id = :v", v=version_id)[0] == "published"
    assert _linha(sessao, "SELECT resultado, usado_em IS NOT NULL FROM catalogo_pedidos_de_assinatura WHERE id = :p",
                  p=previa["pedido"]) == ("assinada", True)
    assinada = _auditoria(sessao, "publicacao.versao_assinada")[-1]
    assert assinada["oid"] == PUBLICADOR and assinada["key_id"] == key_id(CONTEUDO) and assinada["hash_do_manifesto"] == linha[2]
    depois = _estado(cliente, automation_id, version_id)
    assert depois["estado"] == "assinada" and depois["pode_assinar"] is False and depois["key_id"] == key_id(CONTEUDO)
    assert cliente.post(f"{API}/versoes/{version_id}/pedido").status_code == 409  # já assinada

    # Pode ir ao Agent (fila e oferta); a volta repetida da Microsoft não vale de novo.
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    assert montar_publicacao(sessao).conferir_versao(version_id) is None
    assert _fragmento(nav.voltar(parametros))["motivo"] == "estado_invalido"
    assert _linha(sessao, "SELECT resultado FROM catalogo_pedidos_de_assinatura WHERE id = :p", p=previa["pedido"])[0] == "assinada"
    historico = cliente.get(f"{API}/situacao").json()["assinaturas"]
    assert any(a["versao_id"] == version_id and a["resultado"] == "assinada" and a["key_id"] == key_id(CONTEUDO) for a in historico)

    _nada_vazou(sessao, publicacao.microsoft, nav, caplog)
    print("\npublicação assinada: aguardando -> prévia (hash fixo) -> login de novo (prompt=login, conta do publicador)"
          " -> Key Vault -> conferida com a chave declarada -> envelope válido pela cadeia -> publicada")


def _nada_vazou(sessao, ms: MicrosoftSimulada, nav: Navegador, caplog) -> None:
    sessao.expire_all()
    banco = " ".join(str(v) for v in sessao.execute(text(
        "SELECT (SELECT string_agg(coalesce(metadata::text,'') || coalesce(after::text,'') || coalesce(before::text,''), ' ') FROM audit_events),"
        " (SELECT string_agg(coalesce(nonce,'') || coalesce(code_verifier,'') || state_hash || vinculo_hash || coalesce(referencia,''), ' ')"
        "  FROM acesso_microsoft_fluxos),"
        " (SELECT string_agg(row_to_json(p)::text, ' ') FROM catalogo_pedidos_de_assinatura p),"
        " (SELECT string_agg(row_to_json(p)::text, ' ') FROM catalogo_publicacoes p),"
        " (SELECT string_agg(row_to_json(p)::text, ' ') FROM catalogo_pedidos_de_declaracao p)")).one() if v)
    logs = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore")))
    respostas = "\n".join(nav.respostas)
    assert re.findall(r"M\.simulado\.[A-Za-z0-9_-]+", banco + respostas + logs) == []
    for segredo in [SEGREDO, *ms.tokens_emitidos, *ms.verificadores]:
        for onde, conteudo in (("banco/auditoria", banco), ("log", logs), ("resposta", respostas)):
            assert segredo not in conteudo, f"{segredo[:14]}… apareceu em {onde}"


# ------------------------------------------------------------------------------------------------ recusas


def test_recusas_da_assinatura_nao_gravam_nada(cliente, sessao, publicacao, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    garantir_declaracao(sessao)
    automation_id, version_id, pacote_id, _ = _versao_com_pacote(sessao)
    ms, cofre = publicacao.microsoft, publicacao.cofre
    nav = Navegador(cliente)
    base = f"{FRONTEND}/automations/{automation_id}#tecnico&assinatura=recusada"

    def recusada(local: str, motivo: str, codigo: str | None = None) -> None:
        assert local.startswith(base), local
        partes = _fragmento(local)
        assert partes["motivo"] == motivo and partes.get("codigo") == codigo and partes["versao"] == str(version_id), partes

    # Outra conta Microsoft (mesmo da Biason) e outro locatário: o cofre nem é chamado.
    recusada(_assinar(cliente, nav, ms, version_id, conta=OUTRA_CONTA), "conta_errada")
    recusada(_assinar(cliente, nav, ms, version_id, tenant=OUTRO_TENANT), "tenant_errado")
    assert cofre.chamadas == []
    assert [m["motivo"] for m in _auditoria(sessao, "publicacao.login_recusado")][-2:] == ["conta_errada", "tenant_errado"]

    # Cancelou na Microsoft.
    pedido = _pedido(cliente, nav, version_id)
    url = nav.comecar(f"{API}/versoes/{version_id}/assinar", json={"pedido": pedido["pedido"]})
    recusada(nav.voltar(ms.cancelar(url)), "provedor_indisponivel")

    # Pedido vencido (10 min): antes de ir à Microsoft (410) e na volta (pedido_invalido).
    pedido = _pedido(cliente, nav, version_id)
    sessao.execute(text("UPDATE catalogo_pedidos_de_assinatura SET expira_em = now() - interval '1 second' WHERE id = :p"),
                   {"p": pedido["pedido"]})
    sessao.commit()
    assert cliente.post(f"{API}/versoes/{version_id}/assinar", json={"pedido": pedido["pedido"]}).status_code == 410
    pedido = _pedido(cliente, nav, version_id)
    url = nav.comecar(f"{API}/versoes/{version_id}/assinar", json={"pedido": pedido["pedido"]})
    sessao.execute(text("UPDATE catalogo_pedidos_de_assinatura SET expira_em = now() - interval '1 second' WHERE id = :p"),
                   {"p": pedido["pedido"]})
    sessao.commit()
    parametros = ms.entrar(url, TENANT, PUBLICADOR)
    recusada(nav.voltar(parametros), "pedido_invalido")
    # Reaproveitado: a mesma volta de novo (o fluxo já foi gasto) e um pedido de outra versão.
    assert _fragmento(nav.voltar(parametros))["motivo"] == "estado_invalido"
    outra = _versao_com_pacote(sessao)[1]
    alheio = _pedido(cliente, nav, outra)
    assert cliente.post(f"{API}/versoes/{version_id}/assinar", json={"pedido": alheio["pedido"]}).status_code == 404
    # Outro navegador (sem o cookie de quem começou): recusa e o fluxo morre.
    pedido = _pedido(cliente, nav, version_id)
    url = nav.comecar(f"{API}/versoes/{version_id}/assinar", json={"pedido": pedido["pedido"]})
    recusada(nav.voltar(ms.entrar(url, TENANT, PUBLICADOR), vinculo="outro-navegador"), "estado_invalido")
    assert cofre.chamadas == []

    # O Key Vault devolve a assinatura de OUTRA chave: conferida localmente, recusada e nada gravado.
    cofre.assinar_com = AGENT
    recusada(_assinar(cliente, nav, ms, version_id), "assinatura_invalida", "ASSINATURA_INVALIDA")
    cofre.assinar_com = None
    # A chave do cofre não está declarada, ou está com outro papel.
    from cryptography.hazmat.primitives.asymmetric import ec

    anterior = cofre.trocar_chave(CHAVE_CONTEUDO, ec.generate_private_key(ec.SECP256R1()))
    recusada(_assinar(cliente, nav, ms, version_id), "chave_nao_declarada", "CHAVE_DESCONHECIDA")
    cofre.trocar_chave(CHAVE_CONTEUDO, AGENT)
    recusada(_assinar(cliente, nav, ms, version_id), "chave_nao_declarada", "PAPEL_ERRADO")
    cofre.trocar_chave(CHAVE_CONTEUDO, anterior)
    # A conta não tem permissão na chave (403 do Key Vault).
    cofre.recusar = "Forbidden"
    recusada(_assinar(cliente, nav, ms, version_id), "cofre_indisponivel")
    cofre.recusar = None
    detalhes = [m.get("detalhe") for m in _auditoria(sessao, "publicacao.assinatura_recusada")]
    assert "assinar: HTTP 403 Forbidden" not in detalhes and any("HTTP 403 Forbidden" in (d or "") for d in detalhes)

    # Nada gravado: sem envelope, sem assinatura no pacote, versão ainda aguardando.
    assert _linha(sessao, "SELECT count(*) FROM catalogo_publicacoes WHERE automation_version_id = :v", v=version_id)[0] == 0
    assert tuple(_linha(sessao, "SELECT signature, signing_key_id, status FROM automation_packages WHERE id = :p", p=pacote_id)) == (
        None, None, "valid")
    assert _linha(sessao, "SELECT status FROM automation_versions WHERE id = :v", v=version_id)[0] == "draft"
    assert _estado(cliente, automation_id, version_id)["estado"] == "aguardando"
    motivos = {m for (m,) in sessao.execute(text("SELECT motivo FROM catalogo_pedidos_de_assinatura WHERE automation_version_id = :v"
                                                 " AND resultado = 'recusada'"), {"v": version_id})}
    assert motivos >= {"conta_errada", "tenant_errado", "pedido_invalido", "assinatura_invalida", "chave_nao_declarada",
                       "cofre_indisponivel", "provedor_indisponivel", "estado_invalido"}

    # Depois de tudo isso, com o cofre certo, assina.
    assert _fragmento(_assinar(cliente, nav, ms, version_id)) == {"assinatura": "assinada", "versao": str(version_id)}

    # Quem não publica versões (sem "aprovar" na categoria) nem prepara o pedido.
    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cabecalho:
        assert cliente.post(f"{API}/versoes/{outra}/pedido", headers=cabecalho).status_code == 403
        assert cliente.post(f"{API}/versoes/{outra}/assinar", json={"pedido": alheio["pedido"]}, headers=cabecalho).status_code == 403
        assert cliente.get(f"{API}/situacao", headers=cabecalho).status_code == 403
        assert cliente.post(f"{API}/declaracao/preparar", headers=cabecalho).status_code == 403
    _nada_vazou(sessao, ms, nav, caplog)


def test_versao_antiga_e_externa(cliente, sessao, publicacao) -> None:
    """Versão de antes da publicação assinada fica "sem assinatura" (e pode ser assinada, continuando
    publicada); automação externa (modo direto) não tem o que assinar."""
    garantir_declaracao(sessao)
    automation_id, version_id, _, conteudo = _versao_com_pacote(sessao, publicada=True)
    sessao.execute(text("UPDATE automation_versions SET assinatura_exigida = false WHERE id = :v"), {"v": version_id})
    sessao.commit()
    assert _estado(cliente, automation_id, version_id)["estado"] == "sem_assinatura"
    nav = Navegador(cliente)
    assert _fragmento(_assinar(cliente, nav, publicacao.microsoft, version_id))["assinatura"] == "assinada"
    assert _estado(cliente, automation_id, version_id)["estado"] == "assinada"
    assert _linha(sessao, "SELECT status FROM automation_versions WHERE id = :v", v=version_id)[0] == "published"

    externa_id, externa_versao = automacao(sessao)
    sessao.execute(text("UPDATE automation_versions SET entrypoint_type = 'externa', status = 'published' WHERE id = :v"),
                   {"v": externa_versao})
    sessao.commit()
    assert _estado(cliente, externa_id, externa_versao) == {"estado": "nao_se_aplica", "pode_assinar": False, "assinada_em": None,
                                                           "key_id": None, "hash_do_manifesto": None}
    r = cliente.post(f"{API}/versoes/{externa_versao}/pedido")
    assert r.status_code == 422 and "modo direto" in r.json()["erro"]


# ------------------------------------------------------------------------------------- raiz não criada


def test_raiz_nao_criada_nada_e_publicado(cliente, sessao, publicacao, monkeypatch, tmp_path) -> None:
    garantir_declaracao(sessao)
    automation_id, version_id, _, conteudo = _versao_com_pacote(sessao)
    pronta_id = _versao_com_pacote(sessao)[1]
    from tests.db.confianca_de_teste import assinar_versao

    assinar_versao(sessao, pronta_id)
    monkeypatch.setattr(confianca, "CAMINHO_RAIZ", tmp_path / "raiz-que-nao-existe.pem")

    situacao = cliente.get(f"{API}/situacao").json()
    assert situacao["raiz"] == {"criada": False, "key_id": None} and situacao["declaracao"]["valida"] is False
    assert situacao["declaracao"]["codigo"] == "RAIZ_INVALIDA"
    assert cliente.get(f"{API}/automacoes/{automation_id}").json()["raiz_criada"] is False
    r = cliente.post(f"{API}/versoes/{version_id}/pedido")
    assert r.status_code == 409 and r.json()["codigo"] == "RAIZ_INVALIDA" and "raiz" in r.json()["erro"]
    enviada = cliente.post(f"{API}/declaracao", files={"arquivo": ("declaracao.json", json.dumps(declaracao(maior_sequencia(sessao) + 1)))})
    assert enviada.status_code == 409 and enviada.json()["codigo"] == "RAIZ_INVALIDA"
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    assert montar_publicacao(sessao).conferir_versao(pronta_id) == "RAIZ_INVALIDA"  # nem a assinada vai ao Agent


# -------------------------------------------------------------------------------- declaração de chaves


def _ferramenta_da_raiz():
    caminho = CONTRACTS_ROOT.parent / "tools" / "raiz" / "raiz.py"
    especificacao = importlib.util.spec_from_file_location("ferramenta_raiz_c2", caminho)
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def test_declaracao_de_chaves_preparar_assinar_na_ferramenta_e_enviar(cliente, sessao, publicacao, tmp_path, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    garantir_declaracao(sessao)
    nav = Navegador(cliente)
    ms = publicacao.microsoft

    # Preparar: login do publicador, o Portal lê as duas chaves públicas do Key Vault.
    url = nav.comecar(f"{API}/declaracao/preparar")
    local = nav.voltar(ms.entrar(url, TENANT, PUBLICADOR))
    assert local.startswith(f"{FRONTEND}/settings#publicacao&pedido=pdd_"), local
    pedido_id = _fragmento(local)["pedido"]
    baixado = nav.guardar(cliente.get(f"{API}/declaracao/pedidos/{pedido_id}"))
    assert baixado.status_code == 200 and 'filename="pedido-de-declaracao.json"' in baixado.headers["content-disposition"]
    pedido = baixado.json()
    assert validate_document("release/v1/pedido-de-declaracao.schema.json", pedido) is None
    assert pedido["sequencia"] == maior_sequencia(sessao) + 1
    assert {(c["papel"], c["key_id"]) for c in pedido["chaves"]} == {("agent", key_id(AGENT)), ("conteudo", key_id(CONTEUDO))}
    assert {c["descricao"] for c in pedido["chaves"]} == {f"Key Vault: {CHAVE_AGENT}", f"Key Vault: {CHAVE_CONTEUDO}"}
    assert publicacao.cofre.chamadas == [("chave", CHAVE_AGENT), ("chave", CHAVE_CONTEUDO)]
    # Outra conta: recusada, sem ler o cofre.
    url = nav.comecar(f"{API}/declaracao/preparar")
    assert _fragmento(nav.voltar(ms.entrar(url, TENANT, OUTRA_CONTA))) == {"erro": "conta_errada"}
    assert len(publicacao.cofre.chamadas) == 2

    # A ferramenta da raiz (do pendrive) assina o pedido com a raiz de teste.
    ferramenta = _ferramenta_da_raiz()
    senha = "senha-da-raiz-de-teste-longa"
    (tmp_path / "raiz-privada.pem").write_bytes(ferramenta.cifrar_privada(RAIZ, senha, iteracoes=1000))
    (tmp_path / "pedido-de-declaracao.json").write_bytes(baixado.content)
    saida = io.StringIO()
    assert ferramenta.main(["assinar", "--pedido", str(tmp_path / "pedido-de-declaracao.json"),
                            "--raiz", str(tmp_path / "raiz-privada.pem")], ler_senha=lambda _: senha,
                           perguntar=lambda _: "SIM", saida=saida) == 0, saida.getvalue()
    assinada = (tmp_path / "declaracao.json").read_bytes()

    # Envio: conferida contra a raiz; vira a vigente.
    enviada = nav.guardar(cliente.post(f"{API}/declaracao", files={"arquivo": ("declaracao.json", assinada)}))
    assert enviada.status_code == 201, enviada.text
    assert enviada.json()["sequencia"] == pedido["sequencia"] and enviada.json()["situacao"] == "recebida"
    situacao = cliente.get(f"{API}/situacao").json()
    assert situacao["declaracao"]["sequencia"] == pedido["sequencia"] and situacao["declaracao"]["valida"] is True
    assert 360 <= situacao["declaracao"]["dias_restantes"] <= 365
    assert [d["sequencia"] for d in situacao["declaracoes"]][:1] == [pedido["sequencia"]]
    assert situacao["pedidos_de_declaracao"][0]["id"] == pedido_id
    # A mesma de novo: nada muda.
    assert cliente.post(f"{API}/declaracao", files={"arquivo": ("declaracao.json", assinada)}).json()["situacao"] == "ja_valia"

    # Recusas do envio.
    from cryptography.hazmat.primitives.asymmetric import ec

    outra_raiz = ec.generate_private_key(ec.SECP256R1())
    seq = maior_sequencia(sessao)
    casos = [
        (json.dumps(declaracao(seq + 1, raiz=outra_raiz)), 422, "RAIZ_INVALIDA"),
        (json.dumps(declaracao(seq - 1)), 422, "DECLARACAO_ANTIGA"),
        (json.dumps(declaracao(seq)), 422, "DECLARACAO_ANTIGA"),  # mesma sequência, outro conteúdo
        (json.dumps(declaracao(seq + 1, emitida_em=datetime.now(UTC) - timedelta(days=30),
                               valida_ate=datetime.now(UTC) - timedelta(days=1))), 422, "DECLARACAO_VENCIDA"),
        ("{\"declaracao\": 1.0}", 422, "MANIFESTO_INVALIDO"),
    ]
    for corpo, status, codigo in casos:
        r = cliente.post(f"{API}/declaracao", files={"arquivo": ("declaracao.json", corpo)})
        assert (r.status_code, r.json().get("codigo")) == (status, codigo), (codigo, r.text)
    assert cliente.post(f"{API}/declaracao", files={"arquivo": ("grande.json", b" " * 70_000)}).status_code == 413
    assert maior_sequencia(sessao) == seq
    # As 5 recusas na auditoria (gravadas no mesmo milissegundo: a ordem entre elas não é garantida).
    recusas = [m["codigo"] for m in _auditoria(sessao, "publicacao.declaracao_recusada") if m.get("etapa") == "receber"][-5:]
    assert sorted(recusas) == sorted(["RAIZ_INVALIDA", "DECLARACAO_ANTIGA", "DECLARACAO_ANTIGA", "DECLARACAO_VENCIDA",
                                      "MANIFESTO_INVALIDO"])

    # Só o administrador configura.
    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cabecalho:
        assert cliente.post(f"{API}/declaracao", files={"arquivo": ("d.json", assinada)}, headers=cabecalho).status_code == 403
        assert cliente.get(f"{API}/declaracao/pedidos/{pedido_id}", headers=cabecalho).status_code == 403
    _nada_vazou(sessao, ms, nav, caplog)


# ---------------------------------------------------------------- o Agent só recebe pacote assinado


def test_pacote_sem_assinatura_valida_nao_sai_para_o_agent(cliente, sessao) -> None:
    """Gateway: 409 com o código e ``agent.tentativa.recusada``; fila: não entrega a um Agent e mostra o
    motivo; oferta: não é criada (sem laço). Assinada, sai."""
    from modules.catalog.infrastructure.publicacao import montar_publicacao
    from modules.dispatch.api.fila import despachar_agora
    from tests.db.confianca_de_teste import assinar_versao
    from tests.db.semente import ofertar_agora
    from tests.db.test_agent_execucao import _agent_com_sessao, _item, _pedir

    garantir_declaracao(sessao)
    automation_id, version_id, pacote_id, conteudo = _versao_com_pacote(sessao, publicada=True)
    assert montar_publicacao(sessao).conferir_versao(version_id) == "SEM_ASSINATURA"

    # Fila e oferta: o job espera com o motivo e não vira oferta.
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa'"))
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE status IN ('queued', 'ready')"))
    sessao.commit()
    ag, token = _agent_com_sessao(cliente, sessao)
    job_id = _pedir(cliente, version_id, [_item("5081", "100")])["jobs"][0]["job_id"]
    assert [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_id] == []
    linha = next(j for j in cliente.get("/api/v1/fila").json()["jobs"] if j["job_id"] == job_id)
    assert linha["motivos"][0]["codigo"] == "versao_sem_assinatura" and "SEM_ASSINATURA" in linha["motivos"][0]["texto"]
    # Mesmo liberado à força para o Agent, a oferta não é criada: volta à fila com o motivo, sem laço.
    sessao.execute(text("UPDATE task_executions SET status = 'ready', requirements_snapshot = requirements_snapshot ||"
                        " jsonb_build_object('dispatch', jsonb_build_object('required_agent_id', CAST(:a AS text))) WHERE id = :t"),
                   {"a": ag.agent_id, "t": job_id})
    sessao.commit()
    resultado = [x for x in ofertar_agora(sessao).results if x.task_execution_id == job_id]
    assert resultado and not resultado[0].scheduled and resultado[0].reason == "VERSAO_SEM_ASSINATURA"
    tarefa = _linha(sessao, "SELECT status, last_scheduling_failure, available_at > now() FROM task_executions WHERE id = :t", t=job_id)
    assert tarefa[0] == "queued" and tarefa[1]["code"] == "VERSAO_SEM_ASSINATURA" and tarefa[1]["publicacao"] == "SEM_ASSINATURA" and tarefa[2]
    assert [x for x in ofertar_agora(sessao).results if x.task_execution_id == job_id] == []  # não volta sozinho
    assert _linha(sessao, "SELECT count(*) FROM execution_offers o JOIN execution_attempts a ON a.id = o.execution_attempt_id"
                          " WHERE a.task_execution_id = :t", t=job_id)[0] == 0

    # Gateway: uma tentativa deste Agent com o pacote sem assinatura → 409 com o código e auditoria.
    tentativa = novo("att")
    sessao.execute(text("INSERT INTO execution_attempts (id, task_execution_id, attempt_number, status, agent_id, agent_instance_id,"
                        " executor_type, executor_id, package_id) VALUES (:i, :t, 9, 'offered', :a, :ai, 'agent', :a, :p)"),
                   {"i": tentativa, "t": job_id, "a": ag.agent_id, "ai": ag.instance_id, "p": pacote_id})
    sessao.commit()
    cabecalho = {"Authorization": f"Bearer {token}"}
    base = f"/api/v1/agent-gateway/attempts/{tentativa}"
    r = cliente.get(f"{base}/package", headers=cabecalho)
    assert r.status_code == 409 and r.json() == {"erro": "pacote sem publicação assinada válida", "codigo": "SEM_ASSINATURA"}
    assert cliente.get(f"{base}/package/manifesto", headers=cabecalho).json()["codigo"] == "SEM_ASSINATURA"
    recusas = [x for (x,) in sessao.execute(text("SELECT metadata->>'motivo' FROM audit_events WHERE action = 'agent.tentativa.recusada'"
                                                 " AND resource_id = :t ORDER BY occurred_at"), {"t": tentativa})]
    assert recusas and "SEM_ASSINATURA" in recusas[0]

    # Assinada com uma chave fora da declaração: 409 CHAVE_DESCONHECIDA.
    from cryptography.hazmat.primitives.asymmetric import ec

    assinar_versao(sessao, version_id, conteudo, chave=ec.generate_private_key(ec.SECP256R1()))
    assert cliente.get(f"{base}/package", headers=cabecalho).json()["codigo"] == "CHAVE_DESCONHECIDA"
    # Assinada certo, mas o arquivo guardado foi trocado: 409 HASH_DIFERENTE (o pacote é lido antes de sair).
    assinar_versao(sessao, version_id, conteudo)
    from infrastructure.storage import get_package_storage

    bucket, chave = sessao.execute(text("SELECT s.bucket, s.object_key FROM automation_packages p JOIN stored_objects s"
                                        " ON s.id = p.stored_object_id WHERE p.id = :p"), {"p": pacote_id}).one()
    arquivo = get_package_storage().open_local_path(bucket, chave)
    arquivo.write_bytes(conteudo[:-1] + bytes([conteudo[-1] ^ 1]))
    assert cliente.get(f"{base}/package", headers=cabecalho).json()["codigo"] == "HASH_DIFERENTE"
    arquivo.write_bytes(conteudo)
    # Declaração vencida (gravada à força com sequência maior): 409 DECLARACAO_VENCIDA; depois sai de novo.
    vencida = maior_sequencia(sessao) + 1
    gravar_declaracao(sessao, declaracao(vencida, emitida_em=datetime.now(UTC) - timedelta(days=30),
                                         valida_ate=datetime.now(UTC) - timedelta(seconds=5)))
    try:
        assert cliente.get(f"{base}/package", headers=cabecalho).json()["codigo"] == "DECLARACAO_VENCIDA"
        assert montar_publicacao(sessao).conferir_versao(version_id) == "DECLARACAO_VENCIDA"
    finally:
        sessao.execute(text("DELETE FROM catalogo_declaracoes_de_chaves WHERE sequencia = :s"), {"s": vencida})
        sessao.commit()
    # Válida: o envelope, a declaração e o pacote saem; a fila volta a entregar.
    baixado = cliente.get(f"{base}/package", headers=cabecalho)
    assert baixado.status_code == 200 and baixado.content == conteudo
    envelope = cliente.get(f"{base}/package/manifesto", headers=cabecalho).json()
    declaracao_vigente = cliente.get("/api/v1/agent-gateway/confianca/declaracao", headers=cabecalho)
    assert declaracao_vigente.status_code == 200
    assert confianca.verificar_publicacao(envelope, baixado.content, declaracao=declaracao_vigente.content,
                                          raiz=RAIZ_PEM).assinado_por == key_id(CONTEUDO)
    assert cliente.get("/api/v1/agent-gateway/confianca/declaracao").status_code == 401
    assert cliente.get(f"{base}/package/manifesto").status_code == 401
    sessao.execute(text("UPDATE execution_attempts SET status = 'cancelled' WHERE id = :i"), {"i": tentativa})
    sessao.execute(text("UPDATE task_executions SET status = 'queued', available_at = NULL WHERE id = :t"), {"t": job_id})
    sessao.commit()
    assert [e["modo"] for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_id] == ["agente"]
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE id = :t"), {"t": job_id})
    sessao.commit()


# ------------------------------------------------------------------- assinar no PC (sem Key Vault, Fase 5)


def _ferramenta_do_pc():
    caminho = CONTRACTS_ROOT.parent / "tools" / "publicacao" / "publicacao.py"
    especificacao = importlib.util.spec_from_file_location("ferramenta_publicacao_fase5", caminho)
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def _assinar_no_pc(tmp_path, documento: dict, nome: str = "manifesto-assinado.json") -> bytes:
    """A ferramenta deste PC assina o pedido baixado com a chave de conteúdo DE TESTE (cifrada com senha)."""
    ferramenta = _ferramenta_do_pc()
    senha = "senha-da-chave-de-conteudo-de-teste"
    chave = tmp_path / "chave-conteudo-privada.pem"
    if not chave.exists():
        chave.write_bytes(ferramenta.raiz.cifrar_privada(CONTEUDO, senha, iteracoes=1000))
    pedido = tmp_path / f"pedido-{nome}"
    pedido.write_text(json.dumps(documento, ensure_ascii=False, indent=2), encoding="utf-8")
    assert ferramenta.main(["assinar-automacao", "--pedido", str(pedido), "--saida", str(tmp_path / nome), "--chave", str(chave)],
                           ler_senha=lambda _: senha, perguntar=lambda _: "SIM") == 0
    return (tmp_path / nome).read_bytes()


def _pedido_no_pc(cliente, version_id: int) -> dict:
    r = cliente.post(f"{API}/versoes/{version_id}/pedido-no-pc")
    assert r.status_code == 201, r.text
    return r.json()


def _enviar(cliente, version_id: int, conteudo: bytes, **kwargs):
    return cliente.post(f"{API}/versoes/{version_id}/assinatura", files={"arquivo": ("manifesto-assinado.json", conteudo)}, **kwargs)


def test_assinar_no_pc_sem_key_vault_de_ponta_a_ponta(cliente, sessao, tmp_path) -> None:
    """Sem Key Vault: baixar o pedido, assinar com a ferramenta do PC (chave de conteúdo) e enviar. O Portal
    confere a cadeia inteira e grava como o caminho do Key Vault; a versão vai ao Agent."""
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    sequencia = garantir_declaracao(sessao)
    automation_id, version_id, pacote_id, conteudo = _versao_com_pacote(sessao)
    resumo = cliente.get(f"{API}/automacoes/{automation_id}").json()
    assert resumo["configurada"] is False and resumo["assinar_no_pc"] is True and resumo["pode_publicar"] is True
    assert resumo["versoes"][str(version_id)]["pode_assinar"] is True
    assert cliente.get(f"{API}/situacao").json()["assinar_no_pc"] is True
    assert cliente.post(f"{API}/versoes/{version_id}/pedido").status_code == 404  # o caminho do Key Vault segue desligado
    assert montar_publicacao(sessao).conferir_versao(version_id) == "SEM_ASSINATURA"

    # O pedido: o mesmo manifesto (com a entrada do automation.yaml), 24 h, e o documento que a tela baixa.
    previa = _pedido_no_pc(cliente, version_id)
    documento = previa["documento"]
    assert validate_document("release/v1/pedido-de-assinatura.schema.json", documento) is None
    assert documento["manifesto"] == previa["manifesto"] and documento["hash_do_manifesto"] == previa["hash_do_manifesto"]
    assert documento["pedido"] == previa["pedido"] and documento["versao_id"] == version_id
    assert previa["entrada"] == previa["manifesto"]["entrada"] == {"modo": "tela", "tipo": "python-module", "modulo": "dominio_folha.cli"}
    validade = datetime.fromisoformat(previa["expira_em"].replace("Z", "+00:00")) - datetime.now(UTC)
    assert timedelta(hours=23) < validade <= timedelta(hours=24)

    # Assinado no PC e enviado: publicado, como no caminho do Key Vault.
    envelope_bytes = _assinar_no_pc(tmp_path, documento)
    r = _enviar(cliente, version_id, envelope_bytes)
    assert r.status_code == 201, r.text
    assert r.json() == {"situacao": "assinada", "automation_id": automation_id, "versao_id": version_id, "key_id": key_id(CONTEUDO),
                        "hash_do_manifesto": previa["hash_do_manifesto"]}
    linha = _linha(sessao, "SELECT envelope, key_id, manifesto_sha256, declaracao_sequencia, pedido_id, conta_microsoft_oid"
                           " FROM catalogo_publicacoes WHERE automation_version_id = :v", v=version_id)
    assert linha[0] == json.loads(envelope_bytes)
    assert tuple(linha[1:]) == (key_id(CONTEUDO), previa["hash_do_manifesto"], sequencia, previa["pedido"], None)
    vigente = _linha(sessao, "SELECT documento FROM catalogo_declaracoes_de_chaves ORDER BY sequencia DESC LIMIT 1")[0]
    assert confianca.verificar_publicacao(linha[0], conteudo, declaracao=vigente, raiz=RAIZ_PEM).entrada["modulo"] == "dominio_folha.cli"
    pacote = _linha(sessao, "SELECT signature, signature_algorithm, signing_key_id, status FROM automation_packages WHERE id = :p", p=pacote_id)
    assert tuple(pacote) == (linha[0]["assinaturas"][0]["assinatura"], "ES256", key_id(CONTEUDO), "published")
    assert _linha(sessao, "SELECT status FROM automation_versions WHERE id = :v", v=version_id)[0] == "published"
    assert _linha(sessao, "SELECT resultado FROM catalogo_pedidos_de_assinatura WHERE id = :p", p=previa["pedido"])[0] == "assinada"
    assinada = _auditoria(sessao, "publicacao.versao_assinada")[-1]
    assert assinada["origem"] == "pc" and assinada["key_id"] == key_id(CONTEUDO) and "oid" not in assinada
    assert _estado(cliente, automation_id, version_id)["estado"] == "assinada"
    assert montar_publicacao(sessao).conferir_versao(version_id) is None  # a fila e a oferta passam a entregar
    historico = cliente.get(f"{API}/situacao").json()["assinaturas"]
    assert any(a["versao_id"] == version_id and a["resultado"] == "assinada" for a in historico)

    # O mesmo arquivo de novo: o pedido já foi usado.
    de_novo = _enviar(cliente, version_id, envelope_bytes)
    assert de_novo.status_code == 422 and de_novo.json()["motivo"] == "pedido_invalido"
    assert cliente.post(f"{API}/versoes/{version_id}/pedido-no-pc").status_code == 409  # já assinada


def test_assinar_no_pc_recusas_nao_gravam_nada(cliente, sessao, tmp_path) -> None:
    from cryptography.hazmat.primitives.asymmetric import ec

    garantir_declaracao(sessao)
    _, version_id, pacote_id, _ = _versao_com_pacote(sessao)
    previa = _pedido_no_pc(cliente, version_id)
    manifesto = previa["manifesto"]

    def envelope(chave, documento=None, assinatura=None) -> bytes:
        documento = manifesto if documento is None else documento
        return json.dumps({"manifesto": documento, "assinaturas": [
            {"key_id": key_id(chave), "alg": "ES256", "assinatura": assinatura or confianca.assinar(chave, documento)}]}).encode()

    def recusada(conteudo: bytes, motivo: str, codigo: str) -> None:
        r = _enviar(cliente, version_id, conteudo)
        assert (r.status_code, r.json().get("motivo"), r.json().get("codigo")) == (422, motivo, codigo), r.text

    outra = ec.generate_private_key(ec.SECP256R1())
    recusada(envelope(AGENT), "envelope_invalido", "PAPEL_ERRADO")                    # chave do Agent
    recusada(envelope(outra), "envelope_invalido", "CHAVE_DESCONHECIDA")              # chave fora da declaração
    recusada(envelope(CONTEUDO, assinatura=confianca.assinar(CONTEUDO, {**manifesto, "versao": "9.9.9"})),
             "envelope_invalido", "ASSINATURA_INVALIDA")                              # assinatura de outro manifesto
    recusada(b'{"manifesto": 1.0}', "envelope_invalido", "MANIFESTO_INVALIDO")
    sem_entrada = {k: v for k, v in manifesto.items() if k != "entrada"}
    recusada(envelope(CONTEUDO, sem_entrada), "envelope_invalido", "MANIFESTO_INVALIDO")
    # Assinado certo, mas não é o manifesto que o Portal preparou (outro publicado_em): não há pedido.
    recusada(envelope(CONTEUDO, {**manifesto, "publicado_em": "2026-01-01T00:00:00Z"}), "pedido_invalido", "PEDIDO_INVALIDO")
    # Pedido de outra versão.
    outra_versao = _versao_com_pacote(sessao)[1]
    alheio = _pedido_no_pc(cliente, outra_versao)
    recusada(envelope(CONTEUDO, alheio["manifesto"]), "pedido_invalido", "PEDIDO_INVALIDO")
    # Grande demais.
    assert _enviar(cliente, version_id, b" " * 70_000).status_code == 413

    # Nada gravado; as recusas ficam na auditoria; o pedido continua aberto.
    assert _linha(sessao, "SELECT count(*) FROM catalogo_publicacoes WHERE automation_version_id = :v", v=version_id)[0] == 0
    assert tuple(_linha(sessao, "SELECT signature, status FROM automation_packages WHERE id = :p", p=pacote_id)) == (None, "valid")
    recusas = [m for m in _auditoria(sessao, "publicacao.assinatura_recusada") if m.get("origem") == "pc"][-7:]
    assert sorted(m.get("codigo", "") for m in recusas) == sorted(["PAPEL_ERRADO", "CHAVE_DESCONHECIDA", "ASSINATURA_INVALIDA",
                                                                   "MANIFESTO_INVALIDO", "MANIFESTO_INVALIDO", "", ""])
    assert _linha(sessao, "SELECT resultado FROM catalogo_pedidos_de_assinatura WHERE id = :p", p=previa["pedido"])[0] is None

    # Pedido vencido: recusado; com um pedido novo, assina.
    sessao.execute(text("UPDATE catalogo_pedidos_de_assinatura SET expira_em = now() - interval '1 second' WHERE id = :p"),
                   {"p": previa["pedido"]})
    sessao.commit()
    recusada(_assinar_no_pc(tmp_path, {**previa["documento"], "valido_ate": "2099-01-01T00:00:00Z"}, "vencido.json"),
             "pedido_invalido", "PEDIDO_INVALIDO")
    novo_pedido = _pedido_no_pc(cliente, version_id)
    assert _enviar(cliente, version_id, _assinar_no_pc(tmp_path, novo_pedido["documento"], "novo.json")).status_code == 201

    # Quem não publica versões desta automação nem prepara nem envia.
    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cabecalho:
        assert cliente.post(f"{API}/versoes/{outra_versao}/pedido-no-pc", headers=cabecalho).status_code == 403
        assert _enviar(cliente, outra_versao, envelope(CONTEUDO, alheio["manifesto"]), headers=cabecalho).status_code == 403


def test_assinar_no_pc_precisa_da_raiz_da_chave_de_conteudo_e_de_uma_entrada_que_o_agent_roda(cliente, sessao, monkeypatch,
                                                                                              tmp_path) -> None:
    garantir_declaracao(sessao)
    automation_id, version_id, _, _ = _versao_com_pacote(sessao)

    # browser-playwright ainda não roda pelo Portal Biason: o pedido é recusado com o motivo.
    sessao.execute(text("UPDATE automation_versions SET manifest = jsonb_set(manifest, '{entrypoint}', CAST(:e AS jsonb))"
                        " WHERE id = :v"), {"e": json.dumps({"type": "browser-playwright", "module": "robo.web"}), "v": version_id})
    sessao.commit()
    r = cliente.post(f"{API}/versoes/{version_id}/pedido-no-pc")
    assert r.status_code == 422 and "browser-playwright ainda não roda" in r.json()["erro"]

    # Sem raiz: nada de pedido nem de envio.
    pronta = _versao_com_pacote(sessao)[1]
    envelope_bytes = _assinar_no_pc(tmp_path, _pedido_no_pc(cliente, pronta)["documento"])
    with monkeypatch.context() as sem_raiz:
        sem_raiz.setattr(confianca, "CAMINHO_RAIZ", tmp_path / "raiz-que-nao-existe.pem")
        assert cliente.get(f"{API}/automacoes/{automation_id}").json()["assinar_no_pc"] is False
        r = cliente.post(f"{API}/versoes/{pronta}/pedido-no-pc")
        assert r.status_code == 409 and r.json()["codigo"] == "RAIZ_INVALIDA"
        r = _enviar(cliente, pronta, envelope_bytes)
        assert (r.status_code, r.json()["motivo"], r.json()["codigo"]) == (422, "raiz_nao_criada", "RAIZ_INVALIDA")

    # Declaração vigente sem chave de conteúdo: não dá para assinar no PC.
    so_agent = maior_sequencia(sessao) + 1
    gravar_declaracao(sessao, declaracao(so_agent, chaves=((AGENT, "agent"),)))
    try:
        assert cliente.get(f"{API}/automacoes/{automation_id}").json()["assinar_no_pc"] is False
        r = cliente.post(f"{API}/versoes/{pronta}/pedido-no-pc")
        assert r.status_code == 409 and r.json()["codigo"] == "CHAVE_DESCONHECIDA"
        r = _enviar(cliente, pronta, envelope_bytes)
        assert (r.status_code, r.json()["codigo"]) == (422, "CHAVE_DESCONHECIDA")
    finally:
        sessao.execute(text("DELETE FROM catalogo_declaracoes_de_chaves WHERE sequencia = :s"), {"s": so_agent})
        sessao.commit()
    # Com a declaração de volta, o mesmo arquivo (o pedido continuou aberto) publica.
    assert _enviar(cliente, pronta, envelope_bytes).status_code == 201


# ------------------------------------------------------------------ Agent 0.5.0: assinar no Portal (ADR-066)

SENHA_DA_CHAVE = "senha-da-chave-do-Portal-NUNCA-aparece-42"


def _pasta_da_chave(tmp_path, chave, senha: str = SENHA_DA_CHAVE):
    from cryptography.hazmat.primitives import serialization

    pasta = tmp_path / "chave-do-portal"
    pasta.mkdir()
    (pasta / "chave-conteudo-privada.pem").write_bytes(chave.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.BestAvailableEncryption(senha.encode())))
    (pasta / "chave-conteudo.pem").write_text(confianca.pem_da_chave(chave.public_key()), encoding="ascii")
    return pasta


@pytest.fixture
def chave_no_portal(monkeypatch, tmp_path):
    import modules.catalog.application.publicacao as aplicacao
    from infrastructure.config import get_settings

    pasta = _pasta_da_chave(tmp_path, CONTEUDO)
    monkeypatch.setenv("PUBLICACAO_PASTA_DA_CHAVE", str(pasta))
    monkeypatch.setattr(aplicacao, "TENTATIVAS_DA_SENHA", aplicacao.TentativasDaSenha())
    get_settings.cache_clear()
    yield pasta
    get_settings.cache_clear()


def test_assinar_no_portal_com_uma_senha_para_o_conjunto(cliente, sessao, chave_no_portal, caplog) -> None:
    """A chave de conteúdo cifrada no servidor; a senha vem da tela, abre a chave na memória e assina cada versão pelo
    mesmo caminho do envelope do PC. A senha nunca volta na resposta, na auditoria ou no log."""
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    caplog.set_level(logging.DEBUG)
    sequencia = garantir_declaracao(sessao)
    automation_id, version_id, pacote_id, conteudo = _versao_com_pacote(sessao)
    _, outra_id, _, _ = _versao_com_pacote(sessao)
    resumo = cliente.get(f"{API}/automacoes/{automation_id}").json()
    assert resumo["assinar_no_portal"] is True and resumo["versoes"][str(version_id)]["pode_assinar"] is True
    respostas: list[str] = []

    def assinar(versoes, senha=SENHA_DA_CHAVE, **kwargs):
        r = cliente.post(f"{API}/assinar-no-portal", json={"versoes": versoes, "senha": senha}, **kwargs)
        respostas.append(r.text + " " + " ".join(f"{k}: {v}" for k, v in r.headers.items()))
        return r

    # Senha errada: nada assinado, auditoria sem o valor.
    errada = assinar([version_id], senha="senha-errada-que-tambem-nao-aparece")
    assert errada.status_code == 422 and errada.json() == {"erro": "Senha incorreta.", "codigo": "SENHA_INCORRETA"}
    assert _auditoria(sessao, "publicacao.senha_recusada")[-1] == {"versoes": [version_id]}
    assert _estado(cliente, automation_id, version_id)["estado"] != "assinada"

    # A senha certa assina as duas de uma vez, cada uma conferida e publicada; a primeira pelo pedido que a tela mostrou
    # (o hash conferido é o assinado), a outra por um pedido novo.
    mostrado = _pedido_no_pc(cliente, version_id)
    r = cliente.post(f"{API}/assinar-no-portal", json={"versoes": [version_id, outra_id], "senha": SENHA_DA_CHAVE,
                                                       "pedidos": {str(version_id): mostrado["pedido"]}})
    respostas.append(r.text)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["key_id"], corpo["assinadas"], corpo["recusadas"]) == (key_id(CONTEUDO), 2, 0)
    assert [v["situacao"] for v in corpo["versoes"]] == ["assinada", "assinada"]
    assert r.headers["cache-control"] == "no-store"
    linha = _linha(sessao, "SELECT envelope, key_id, declaracao_sequencia, pedido_id, manifesto_sha256 FROM catalogo_publicacoes"
                           " WHERE automation_version_id = :v", v=version_id)
    assert tuple(linha[1:]) == (key_id(CONTEUDO), sequencia, mostrado["pedido"], mostrado["hash_do_manifesto"])
    vigente = _linha(sessao, "SELECT documento FROM catalogo_declaracoes_de_chaves ORDER BY sequencia DESC LIMIT 1")[0]
    assert confianca.verificar_publicacao(linha[0], conteudo, declaracao=vigente, raiz=RAIZ_PEM).entrada["modulo"] == "dominio_folha.cli"
    assert _linha(sessao, "SELECT status FROM automation_packages WHERE id = :p", p=pacote_id)[0] == "published"
    assert montar_publicacao(sessao).conferir_versao(version_id) is None
    assert [a["origem"] for a in _auditoria(sessao, "publicacao.versao_assinada")[-2:]] == ["portal", "portal"]
    assert _auditoria(sessao, "publicacao.assinada_no_portal")[-1] == {
        "key_id": key_id(CONTEUDO), "versoes": [version_id, outra_id], "assinadas": [version_id, outra_id]}

    # De novo: a versão já assinada é recusada sozinha, sem derrubar o pedido.
    de_novo = assinar([version_id])
    assert de_novo.status_code == 200 and de_novo.json()["versoes"][0]["situacao"] == "recusada"
    assert de_novo.json()["versoes"][0]["status"] == 409

    # Corpo fora do formato (inclusive JSON quebrado com a senha dentro): a resposta nunca ecoa o que chegou.
    assert assinar([]).status_code == 422
    quebrado = cliente.post(f"{API}/assinar-no-portal", content=b'{"senha": "' + SENHA_DA_CHAVE.encode() + b'", ',
                            headers={"content-type": "application/json"})
    respostas.append(quebrado.text)
    assert quebrado.status_code == 422
    so_texto = cliente.post(f"{API}/assinar-no-portal", json=SENHA_DA_CHAVE)
    respostas.append(so_texto.text)
    assert so_texto.status_code == 422

    for texto in respostas + [caplog.text, json.dumps(_auditoria(sessao, "publicacao.senha_recusada")),
                              json.dumps(_auditoria(sessao, "publicacao.assinada_no_portal"))]:
        assert SENHA_DA_CHAVE not in texto and "senha-errada-que-tambem-nao-aparece" not in texto


def test_assinar_no_portal_recusas_e_limite_de_senhas(cliente, sessao, monkeypatch, tmp_path) -> None:
    from cryptography.hazmat.primitives.asymmetric import ec

    import modules.catalog.application.publicacao as aplicacao
    from infrastructure.config import get_settings

    garantir_declaracao(sessao)
    automation_id, version_id, _, _ = _versao_com_pacote(sessao)
    monkeypatch.setattr(aplicacao, "TENTATIVAS_DA_SENHA", aplicacao.TentativasDaSenha())

    def assinar(senha=SENHA_DA_CHAVE):
        return cliente.post(f"{API}/assinar-no-portal", json={"versoes": [version_id], "senha": senha})

    # Sem a pasta da chave: o Portal não assina. Vazia, não só sem a variável: o backend/.env deste PC pode ter a pasta
    # da chave de verdade, e as configurações também leem o .env (a variável de ambiente vale por cima).
    monkeypatch.setenv("PUBLICACAO_PASTA_DA_CHAVE", "")
    get_settings.cache_clear()
    estado = cliente.get(f"{API}/automacoes/{automation_id}").json()
    assert estado["assinar_no_portal"] is False
    assert estado["impedimento_no_portal"] == "sem_configuracao"
    assert (assinar().status_code, assinar().json()["codigo"]) == (404, "SEM_CHAVE_NO_PORTAL")

    # Uma chave que a declaração vigente não tem: recusada sem nem pedir a senha.
    monkeypatch.setenv("PUBLICACAO_PASTA_DA_CHAVE", str(_pasta_da_chave(tmp_path, ec.generate_private_key(ec.SECP256R1()))))
    get_settings.cache_clear()
    estado = cliente.get(f"{API}/automacoes/{automation_id}").json()
    assert estado["assinar_no_portal"] is False
    assert estado["impedimento_no_portal"] == "chave_fora_da_declaracao"
    r = assinar()
    assert (r.status_code, r.json()["codigo"]) == (409, "CHAVE_DESCONHECIDA")
    get_settings.cache_clear()

    # A declaração aceita a pública, mas o servidor precisa conseguir ler a privada cifrada.
    pasta_incompleta = tmp_path / "incompleta"
    pasta_incompleta.mkdir()
    (pasta_incompleta / "chave-conteudo.pem").write_text(confianca.pem_da_chave(CONTEUDO.public_key()), encoding="ascii")
    monkeypatch.setenv("PUBLICACAO_PASTA_DA_CHAVE", str(pasta_incompleta))
    get_settings.cache_clear()
    estado = cliente.get(f"{API}/automacoes/{automation_id}").json()
    assert estado["assinar_no_portal"] is False
    assert estado["impedimento_no_portal"] == "chave_indisponivel"
    r = assinar()
    assert (r.status_code, r.json()["codigo"]) == (409, "SEM_CHAVE_NO_PORTAL")

    # A chave certa: cinco senhas erradas em 15 min bloqueiam a pessoa, até com a certa.
    (tmp_path / "certa").mkdir()
    monkeypatch.setenv("PUBLICACAO_PASTA_DA_CHAVE", str(_pasta_da_chave(tmp_path / "certa", CONTEUDO)))
    get_settings.cache_clear()
    for _ in range(5):
        assert assinar("senha-errada").json()["codigo"] == "SENHA_INCORRETA"
    bloqueada = assinar()
    assert (bloqueada.status_code, bloqueada.json()["codigo"]) == (429, "MUITAS_TENTATIVAS")
    assert _estado(cliente, automation_id, version_id)["estado"] != "assinada"
    get_settings.cache_clear()


def test_assinar_no_portal_pede_publicar_cada_versao(cliente, sessao, chave_no_portal, monkeypatch) -> None:
    garantir_declaracao(sessao)
    _, version_id, _, _ = _versao_com_pacote(sessao)
    _, email = _pessoa(sessao)  # sem permissão para publicar
    with com_login(cliente, email) as cabecalho:
        r = cliente.post(f"{API}/assinar-no-portal", json={"versoes": [version_id], "senha": SENHA_DA_CHAVE}, headers=cabecalho)
    assert r.status_code == 403, r.text
    assert cliente.post(f"{API}/assinar-no-portal", json={"versoes": [987654321], "senha": SENHA_DA_CHAVE}).status_code == 404
