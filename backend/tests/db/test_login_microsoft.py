"""Login com conta Microsoft (27/11/2026) no PostgreSQL e pela API real, com a Microsoft simulada
(``tests/db/microsoft_simulado.py``): nenhum teste chama login.microsoftonline.com."""

from __future__ import annotations

import logging
import re
import uuid

import pytest
from sqlalchemy import text

from tests.db.microsoft_simulado import MicrosoftSimulada
from tests.db.test_auditoria_completa import _admin_com_senha
from tests.db.test_login_com_codigo import _sem_usuario_injetado
from tests.db.test_times_e_maquinas import SENHA, _pessoa

TENANT = "11111111-2222-3333-4444-555555555555"
OUTRO_TENANT = "99999999-8888-7777-6666-555555555555"
SEGREDO = "segredo-do-aplicativo-NUNCA-aparece-0123456789"
COOKIE = "portal_microsoft_fluxo"
RETORNO = "/api/v1/auth/microsoft/retorno"
FRONTEND = "https://portal.teste.invalid"


@pytest.fixture
def microsoft(monkeypatch):
    """Login Microsoft ligado, com a Microsoft simulada no lugar do MSAL."""
    import modules.access.api.login_microsoft as api
    import modules.access.infrastructure.microsoft as fabrica
    from infrastructure.config import get_settings

    for nome, valor in {"MICROSOFT_LOGIN_LIGADO": "true", "MICROSOFT_TENANT_ID": TENANT,
                        "MICROSOFT_LOGIN_CLIENT_ID": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                        "MICROSOFT_LOGIN_CLIENT_SECRET": SEGREDO, "BACKEND_PUBLIC_URL": "https://portal.teste.invalid:8000",
                        "FRONTEND_URL": FRONTEND}.items():
        monkeypatch.setenv(nome, valor)
    get_settings.cache_clear()
    simulada = MicrosoftSimulada()
    monkeypatch.setattr(fabrica, "montar_provedor", lambda settings: simulada)
    for limite in api.LIMITES.values():
        limite.esquecer()
    yield simulada
    for limite in api.LIMITES.values():
        limite.esquecer()
    get_settings.cache_clear()  # o monkeypatch devolve as variáveis logo depois


class Navegador:
    """Guarda o cookie do fluxo como o navegador faria, e tudo o que o Portal respondeu."""

    def __init__(self, cliente) -> None:
        self.cliente = cliente
        self.vinculo: str | None = None
        self.respostas: list[str] = []

    def _guardar(self, r) -> None:
        self.respostas.append(r.text + " " + " ".join(f"{k}: {v}" for k, v in r.headers.items()))

    def comecar(self, caminho: str = "/api/v1/auth/microsoft/inicio", **kwargs) -> str:
        r = self.cliente.post(caminho, **kwargs)
        self._guardar(r)
        assert r.status_code == 200, r.text
        cookie = r.headers["set-cookie"]
        assert "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower(), cookie
        assert f"Path={RETORNO}" in cookie and "Max-Age=600" in cookie, cookie
        self.vinculo = re.match(rf"{COOKIE}=([^;]+)", cookie).group(1)
        assert r.json()["url"].startswith("https://login.simulado.invalid/")
        return r.json()["url"]

    def voltar(self, parametros: dict[str, str], vinculo: str | None = "do-navegador") -> str:
        """A Microsoft manda o navegador de volta ao retorno; devolve para onde o Portal mandou depois."""
        self.cliente.cookies.clear()
        valor = self.vinculo if vinculo == "do-navegador" else vinculo
        r = self.cliente.get(RETORNO, params=parametros, headers={"cookie": f"{COOKIE}={valor}"} if valor else {},
                             follow_redirects=False)
        self._guardar(r)
        assert r.status_code == 303, r.text
        assert r.headers["referrer-policy"] == "no-referrer"
        assert f'{COOKIE}=""' in r.headers.get("set-cookie", "") or "limite" in r.headers["location"]
        return r.headers["location"]

    def trocar(self, codigo: str):
        r = self.cliente.post("/api/v1/auth/microsoft/troca", json={"c": codigo})
        self._guardar(r)
        return r


def _codigo(destino: str) -> str:
    achado = re.fullmatch(rf"{FRONTEND}/login/microsoft#c=([A-Za-z0-9_-]+)", destino)
    assert achado, destino
    return achado.group(1)


def _token(cliente, email: str) -> dict[str, str]:
    r = cliente.post("/api/v1/auth/login", json={"email": email, "password": SENHA})
    assert r.status_code == 200 and r.json()["access_token"], r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _recusas(sessao, acao: str = "login_microsoft_recusado") -> list[str]:
    sessao.expire_all()
    return [m for (m,) in sessao.execute(text("SELECT metadata->>'motivo' FROM audit_events WHERE action = :a ORDER BY occurred_at"),
                                         {"a": acao})]


def test_desligado_por_padrao_tudo_404_e_opcoes_diz_nao(cliente) -> None:
    assert cliente.get("/api/v1/auth/opcoes").json() == {"microsoft": False}
    assert cliente.post("/api/v1/auth/microsoft/inicio", json={}).status_code == 404
    assert cliente.post("/api/v1/auth/microsoft/ligar").status_code == 404
    assert cliente.get(RETORNO, params={"code": "x", "state": "y"}, follow_redirects=False).status_code == 404
    assert cliente.post("/api/v1/auth/microsoft/troca", json={"c": "x"}).status_code == 404
    assert cliente.get("/api/v1/auth/microsoft/conta").status_code == 404
    with _sem_usuario_injetado(cliente):  # 404 antes mesmo de pedir o login
        assert cliente.post("/api/v1/auth/microsoft/ligar").status_code == 404
        assert cliente.get("/api/v1/auth/microsoft/conta").status_code == 404


def test_ligado_mas_incompleto_ou_de_varios_locatarios_continua_desligado() -> None:
    from infrastructure.config import Settings

    base = {"microsoft_login_ligado": True, "microsoft_tenant_id": TENANT, "microsoft_login_client_id": "app",
            "microsoft_login_client_secret": SEGREDO}
    assert Settings(_env_file=None, **base).microsoft_login_ativo is True
    assert Settings(_env_file=None, **{**base, "microsoft_login_client_secret": ""}).microsoft_login_ativo is False
    assert Settings(_env_file=None, **{**base, "microsoft_login_client_id": " "}).microsoft_login_ativo is False
    for tenant in ("common", "organizations", "consumers", "biason.net", ""):
        assert Settings(_env_file=None, **{**base, "microsoft_tenant_id": tenant}).microsoft_login_ativo is False
    assert Settings(_env_file=None, **{**base, "microsoft_login_ligado": False}).microsoft_login_ativo is False
    s = Settings(_env_file=None, **base, backend_public_url="https://portal.biason.net:8000/")
    assert s.microsoft_login_retorno == "https://portal.biason.net:8000/api/v1/auth/microsoft/retorno"
    assert SEGREDO not in repr(s) and SEGREDO not in str(s.model_dump())


def test_login_microsoft_ligar_entrar_recusas_e_desligar(cliente, sessao, microsoft, caplog, monkeypatch) -> None:
    import modules.access.api.login_microsoft as api
    from modules.access.application.login_microsoft import LimitePorOrigem

    # Este teste faz muitos logins em segundos; o limite por IP tem o teste dele (abaixo).
    for grupo in list(api.LIMITES):
        monkeypatch.setitem(api.LIMITES, grupo, LimitePorOrigem(1000, 60))
    caplog.set_level(logging.DEBUG)
    oid = str(uuid.uuid4())
    uid, email = _pessoa(sessao)
    _, email_admin = _admin_com_senha(sessao)
    nav = Navegador(cliente)

    with _sem_usuario_injetado(cliente):
        assert cliente.get("/api/v1/auth/opcoes").json() == {"microsoft": True}
        pessoa, admin = _token(cliente, email), _token(cliente, email_admin)

        # Sem vínculo: a Microsoft confirma quem é, mas ninguém no Portal tem esse par → recusa, sem sessão.
        url = nav.comecar(json={})
        assert "prompt=" not in url and "code_challenge_method=S256" in url
        assert nav.voltar(microsoft.entrar(url, TENANT, oid, email=email)) == f"{FRONTEND}/login/microsoft#erro=sem_vinculo"
        assert _recusas(sessao)[-1] == "sem_vinculo"

        # Ligar exige login (senha + código: canal verificado); quem liga é a própria pessoa.
        assert cliente.post("/api/v1/auth/microsoft/ligar").status_code == 401
        assert cliente.get("/api/v1/auth/microsoft/conta", headers=pessoa).json() == {"ligada": False, "desde": None}
        url = nav.comecar("/api/v1/auth/microsoft/ligar", headers=pessoa)
        assert "prompt=select_account" in url
        assert nav.voltar(microsoft.entrar(url, TENANT, oid.upper(), email=email)) == f"{FRONTEND}/settings?microsoft=ligada#conta"
        sessao.expire_all()
        linha = sessao.execute(text("SELECT microsoft_tenant_id, microsoft_object_id, microsoft_ligado_em FROM users WHERE id = :u"),
                               {"u": uid}).one()
        assert linha[0] == TENANT and linha[1] == oid and linha[2] is not None  # (tid, oid) em minúsculas
        assert cliente.get("/api/v1/auth/microsoft/conta", headers=pessoa).json()["ligada"] is True
        listada = next(u for u in cliente.get("/api/v1/users", headers=admin).json() if u["id"] == uid)
        assert listada["microsoft_ligado_em"] is not None and "microsoft_object_id" not in listada
        assert cliente.post("/api/v1/auth/microsoft/ligar", headers=pessoa).status_code == 409  # já ligada

        # Entrar: o retorno vira um código de troca (60 s, uso único) e a troca dá a MESMA sessão do login por senha.
        url = nav.comecar(json={"destino": "/settings#conta"})
        parametros = microsoft.entrar(url, TENANT, oid, email=email)
        codigo = _codigo(nav.voltar(parametros))
        r = nav.trocar(codigo)
        assert r.status_code == 200, r.text
        assert r.json()["destino"] == "/settings#conta" and r.json()["token_type"] == "bearer"
        assert cliente.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()["id"] == uid
        sessao.expire_all()
        via = sessao.execute(text("SELECT metadata->>'via' FROM audit_events WHERE action = 'login_succeeded' AND resource_id = :u "
                                  "ORDER BY occurred_at DESC LIMIT 1"), {"u": str(uid)}).scalar()
        assert via == "microsoft"
        # Código de troca reaproveitado, retorno repetido (state usado) e state inventado: recusados.
        assert nav.trocar(codigo).status_code == 410
        assert nav.voltar(parametros) == f"{FRONTEND}/login/microsoft#erro=estado_invalido"
        assert nav.voltar({"code": "qualquer", "state": "inventado"}) == f"{FRONTEND}/login/microsoft#erro=estado_invalido"
        assert nav.trocar("codigo-inventado").status_code == 410

        # Outro navegador (sem o cookie de quem começou, ou com outro): recusa e o fluxo morre.
        url = nav.comecar(json={})
        parametros = microsoft.entrar(url, TENANT, oid)
        trocas_antes = microsoft.trocas
        assert nav.voltar(parametros, vinculo=None).endswith("#erro=estado_invalido")
        assert nav.voltar(parametros, vinculo="outro-navegador").endswith("#erro=estado_invalido")
        assert nav.voltar(parametros).endswith("#erro=estado_invalido")  # nem o certo, depois disso
        assert microsoft.trocas == trocas_antes  # o código da Microsoft nem chegou a ser trocado

        # Fluxo vencido (10 min) e código de troca vencido (60 s).
        url = nav.comecar(json={})
        sessao.execute(text("UPDATE acesso_microsoft_fluxos SET expira_em = now() - interval '1 second' WHERE usado_em IS NULL"))
        sessao.commit()
        assert nav.voltar(microsoft.entrar(url, TENANT, oid)).endswith("#erro=estado_invalido")
        url = nav.comecar(json={})
        codigo = _codigo(nav.voltar(microsoft.entrar(url, TENANT, oid)))
        sessao.execute(text("UPDATE acesso_microsoft_trocas SET expira_em = now() - interval '1 second' WHERE usado_em IS NULL"))
        sessao.commit()
        vencido = nav.trocar(codigo)
        assert vencido.status_code == 410 and vencido.json()["motivo"] == "estado_invalido" and "access_token" not in vencido.json()

        # Locatário errado (conta de outra organização) e pessoa que cancelou na Microsoft.
        url = nav.comecar(json={})
        assert nav.voltar(microsoft.entrar(url, OUTRO_TENANT, oid)).endswith("#erro=tenant_errado")
        url = nav.comecar(json={})
        assert nav.voltar(microsoft.cancelar(url)).endswith("#erro=provedor_indisponivel")

        # Destino só interno: URL externa, //host, barra invertida ou tela que não existe → recusa.
        for destino in ("https://evil.example/x", "//evil.example/x", "/\\evil.example", "/nao-existe", "javascript:alert(1)",
                        "/settings/../../x?y=<script>"):
            r = cliente.post("/api/v1/auth/microsoft/inicio", json={"destino": destino})
            assert r.status_code == 422 and "set-cookie" not in r.headers, destino

        # Conta inativa: a Microsoft confirma, o Portal recusa e não cria sessão.
        sessao.execute(text("UPDATE users SET is_active = false WHERE id = :u"), {"u": uid})
        sessao.commit()
        url = nav.comecar(json={})
        assert nav.voltar(microsoft.entrar(url, TENANT, oid)).endswith("#erro=conta_inativa")
        sessao.execute(text("UPDATE users SET is_active = true WHERE id = :u"), {"u": uid})
        sessao.commit()

        # O mesmo par não liga a outra pessoa.
        uid2, email2 = _pessoa(sessao)
        outra = _token(cliente, email2)
        url = nav.comecar("/api/v1/auth/microsoft/ligar", headers=outra)
        assert nav.voltar(microsoft.entrar(url, TENANT, oid)) == f"{FRONTEND}/settings?microsoft=ja_ligada_a_outra_pessoa#conta"
        sessao.expire_all()
        assert sessao.execute(text("SELECT microsoft_object_id FROM users WHERE id = :u"), {"u": uid2}).scalar() is None
        assert _recusas(sessao, "conta_microsoft.ligacao_recusada")[-1] == "ja_ligada_a_outra_pessoa"

        # Desligar: só quem gerencia usuários; o código pendente e o próximo login Microsoft são recusados.
        url = nav.comecar(json={})
        pendente = _codigo(nav.voltar(microsoft.entrar(url, TENANT, oid)))
        assert cliente.delete(f"/api/v1/users/{uid}/microsoft", headers=outra).status_code == 403
        r = cliente.delete(f"/api/v1/users/{uid}/microsoft", headers=admin)
        assert r.status_code == 200 and r.json() == {"desligada": True}
        assert cliente.delete(f"/api/v1/users/{uid}/microsoft", headers=admin).json() == {"desligada": False}
        assert cliente.delete("/api/v1/users/999999/microsoft", headers=admin).status_code == 404
        sessao.expire_all()
        assert sessao.execute(text("SELECT microsoft_tenant_id, microsoft_object_id, microsoft_ligado_em FROM users WHERE id = :u"),
                              {"u": uid}).one() == (None, None, None)
        quem = sessao.execute(text("SELECT actor_id, metadata->>'oid' FROM audit_events WHERE action = 'conta_microsoft.desligada' "
                                   "AND resource_id = :u"), {"u": str(uid)}).one()
        assert quem[1] == oid and quem[0] != str(uid)
        assert nav.trocar(pendente).status_code == 410  # invalidado ao desligar
        url = nav.comecar(json={})
        assert nav.voltar(microsoft.entrar(url, TENANT, oid)).endswith("#erro=sem_vinculo")
        # Desligada, a pessoa pode ligar de novo (ela mesma).
        url = nav.comecar("/api/v1/auth/microsoft/ligar", headers=pessoa)
        assert nav.voltar(microsoft.entrar(url, TENANT, oid)).endswith("microsoft=ligada#conta")

    # Motivos fixos na auditoria.
    assert set(_recusas(sessao)) >= {"sem_vinculo", "conta_inativa", "tenant_errado", "estado_invalido", "provedor_indisponivel"}

    # Nada de token, segredo, código da Microsoft ou verificador PKCE em resposta, log, auditoria ou banco.
    sessao.expire_all()
    auditoria = sessao.execute(text("SELECT string_agg(coalesce(metadata::text,'') || coalesce(after::text,'') || "
                                    "coalesce(before::text,''), ' ') FROM audit_events")).scalar()
    fluxos = sessao.execute(text("SELECT string_agg(coalesce(nonce,'') || coalesce(code_verifier,'') || state_hash || vinculo_hash, ' ') "
                                 "FROM acesso_microsoft_fluxos")).scalar()
    restantes = sessao.execute(text("SELECT count(*) FROM acesso_microsoft_fluxos WHERE usado_em IS NOT NULL "
                                    "AND (nonce IS NOT NULL OR code_verifier IS NOT NULL)")).scalar()
    assert restantes == 0  # usado: nonce e verificador saem do banco
    trocas = sessao.execute(text("SELECT string_agg(hash, ' ') FROM acesso_microsoft_trocas")).scalar()
    # Só o que o Portal escreveu (o httpx do teste faz o papel do navegador e registra a URL de retorno).
    logs = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore")))
    respostas = "\n".join(nav.respostas)
    codigos_da_microsoft = [c for c in re.findall(r"M\.simulado\.[A-Za-z0-9_-]+", auditoria + respostas + logs)]
    assert codigos_da_microsoft == []
    for segredo in [SEGREDO, *microsoft.tokens_emitidos, *microsoft.verificadores]:
        for onde, conteudo in (("auditoria", auditoria), ("log", logs), ("resposta", respostas)):
            assert segredo not in conteudo, f"{segredo[:12]}… apareceu em {onde}"
    assert codigo not in (trocas or "") and codigo not in auditoria and codigo not in logs
    assert all(v not in (fluxos or "") for v in microsoft.verificadores)  # todos usados: verificadores apagados
    print("\nlogin Microsoft: ligar pela própria pessoa, entrar pela troca de 60 s, recusas com motivo fixo, "
          "destino só interno, desligar pelo admin; nada de token ou segredo fora do servidor")


def test_primeiro_login_liga_sozinho_pelo_upn_e_so_quando_nao_ha_duvida(cliente, sessao, microsoft, monkeypatch) -> None:
    """30/11/2026: o nome de login do Entra (UPN) igual ao e-mail de uma só pessoa ativa, sem conta
    Microsoft, liga no primeiro login. O claim ``email`` sozinho não liga."""
    import modules.access.api.login_microsoft as api
    from infrastructure.config import get_settings
    from modules.access.application.login_microsoft import LimitePorOrigem

    for grupo in list(api.LIMITES):
        monkeypatch.setitem(api.LIMITES, grupo, LimitePorOrigem(1000, 60))
    nav = Navegador(cliente)

    def entrar(oid: str, **identidade) -> str:
        return nav.voltar(microsoft.entrar(nav.comecar(json={}), TENANT, oid, **identidade))

    def ligadas(acao: str = "conta_microsoft.ligada") -> list[tuple[str, str | None]]:
        sessao.expire_all()
        return [tuple(r) for r in sessao.execute(text("SELECT resource_id, metadata->>'automatica' FROM audit_events "
                                                      "WHERE action = :a ORDER BY occurred_at"), {"a": acao})]

    with _sem_usuario_injetado(cliente):
        # Só o claim email (sem UPN): não liga.
        antes = len(ligadas())  # a auditoria guarda o que os testes anteriores fizeram
        uid, email = _pessoa(sessao)
        oid = str(uuid.uuid4())
        assert entrar(oid, email=email).endswith("#erro=sem_vinculo")

        # UPN = e-mail da pessoa (maiúsculas não importam): liga e já entra, com a sessão de sempre.
        r = nav.trocar(_codigo(entrar(oid, email="outro@biason.net", upn=email.upper())))
        assert r.status_code == 200, r.text
        assert cliente.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()["id"] == uid
        sessao.expire_all()
        assert sessao.execute(text("SELECT microsoft_object_id FROM users WHERE id = :u"), {"u": uid}).scalar() == oid
        assert ligadas()[-1] == (str(uid), "true")
        # Da segunda vez, entra pelo par (tid, oid), sem ligar de novo.
        assert nav.trocar(_codigo(entrar(oid, upn=email))).status_code == 200
        assert len(ligadas()) == antes + 1

        # A pessoa já tem outra conta Microsoft: outro oid com o mesmo UPN não toma o lugar.
        assert entrar(str(uuid.uuid4()), upn=email).endswith("#erro=sem_vinculo")

        # Duas pessoas com o mesmo e-mail: não liga nenhuma.
        uid_a, email_a = _pessoa(sessao)
        uid_b, _ = _pessoa(sessao)
        sessao.execute(text("UPDATE users SET email = :e WHERE id = :u"), {"e": email_a.upper(), "u": uid_b})
        sessao.commit()
        assert entrar(str(uuid.uuid4()), upn=email_a).endswith("#erro=sem_vinculo")

        # Pessoa desativada: não liga.
        uid_c, email_c = _pessoa(sessao)
        sessao.execute(text("UPDATE users SET is_active = false WHERE id = :u"), {"u": uid_c})
        sessao.commit()
        assert entrar(str(uuid.uuid4()), upn=email_c).endswith("#erro=sem_vinculo")

        # MICROSOFT_LIGAR_PELO_EMAIL=false: volta a exigir que a pessoa ligue em Configurações.
        uid_d, email_d = _pessoa(sessao)
        monkeypatch.setenv("MICROSOFT_LIGAR_PELO_EMAIL", "false")
        get_settings.cache_clear()
        assert entrar(str(uuid.uuid4()), upn=email_d).endswith("#erro=sem_vinculo")

        assert len(ligadas()) == antes + 1
        sessao.expire_all()
        nenhuma = sessao.execute(text("SELECT count(*) FROM users WHERE id IN (:a, :b, :c, :d) AND microsoft_object_id IS NOT NULL"),
                                 {"a": uid_a, "b": uid_b, "c": uid_c, "d": uid_d}).scalar()
        assert nenhuma == 0


def test_limite_por_ip_e_microsoft_fora_do_ar(cliente, sessao, microsoft) -> None:
    with _sem_usuario_injetado(cliente):
        microsoft.fora_do_ar = True
        r = cliente.post("/api/v1/auth/microsoft/inicio", json={})
        assert r.status_code == 503 and r.json()["motivo"] == "provedor_indisponivel" and "set-cookie" not in r.headers
        assert _recusas(sessao)[-1] == "provedor_indisponivel"
        microsoft.fora_do_ar = False

        # 10 inícios por minuto por IP (o 503 acima já contou um).
        respostas = [cliente.post("/api/v1/auth/microsoft/inicio", json={}).status_code for _ in range(10)]
        assert respostas == [200] * 9 + [429]
        # 20 retornos por minuto por IP: depois, volta à tela com o aviso, sem consultar nada.
        for _ in range(20):
            assert cliente.get(RETORNO, params={"state": "x"}, follow_redirects=False).headers["location"].endswith("#erro=estado_invalido")
        excesso = cliente.get(RETORNO, params={"state": "x"}, follow_redirects=False)
        assert excesso.headers["location"] == f"{FRONTEND}/login/microsoft#erro=limite"
        # 20 trocas por minuto por IP.
        trocas = [cliente.post("/api/v1/auth/microsoft/troca", json={"c": "x"}).status_code for _ in range(21)]
        assert trocas == [410] * 20 + [429]


AGENT_CLIENT = "12345678-aaaa-bbbb-cccc-1234567890ab"


def test_janela_entra_com_a_conta_do_windows_e_sai_com_a_sessao_so_da_maquina(cliente, sessao, microsoft, monkeypatch) -> None:
    """Fase 5c: a janela do Portal Biason traz o id_token do registro do Agent (conta do Windows ou navegador). O Portal
    confere assinatura, emissor, destinatário e validade, acha a pessoa pela conta ligada e devolve a sessão da janela."""
    import time

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from jose import jwk, jwt

    import modules.access.api.login_microsoft as api
    from infrastructure.config import get_settings
    from modules.access.infrastructure.microsoft.id_token import ValidadorDeIdToken
    from tests.db.test_agent_execucao import _agent_com_sessao

    monkeypatch.setenv("MICROSOFT_AGENT_CLIENT_ID", AGENT_CLIENT)
    get_settings.cache_clear()
    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = privada.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    publica = privada.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    jwks = {"keys": [{**jwk.construct(publica.decode(), "RS256").to_dict(), "kid": "k1", "use": "sig"}]}
    monkeypatch.setattr(api, "validador_do_id_token", lambda: ValidadorDeIdToken(TENANT, AGENT_CLIENT, buscar_chaves=lambda t: jwks))

    ag, _ = _agent_com_sessao(cliente, sessao)
    uid, email = _pessoa(sessao)
    oid = str(uuid.uuid4())
    sessao.execute(text("UPDATE users SET microsoft_tenant_id = :t, microsoft_object_id = :o, microsoft_ligado_em = now() WHERE id = :u"),
                   {"t": TENANT, "o": oid, "u": uid})
    sessao.commit()

    def token(**muda) -> str:
        agora = int(time.time())
        claims = {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "aud": AGENT_CLIENT, "tid": TENANT, "oid": oid,
                  "iat": agora, "nbf": agora, "exp": agora + 3600, "name": "Pessoa", "preferred_username": email, **muda}
        return jwt.encode(claims, pem.decode(), algorithm="RS256", headers={"kid": "k1"})

    opcoes = cliente.get("/api/v1/auth/opcoes").json()
    assert opcoes["janela_microsoft"] == {"tenant": TENANT, "client_id": AGENT_CLIENT}

    entrar = lambda corpo: cliente.post("/api/v1/auth/microsoft/janela", json=corpo)  # noqa: E731
    with _sem_usuario_injetado(cliente):
        ok = entrar({"id_token": token(), "janela": ag.agent_id})
        assert ok.status_code == 200, ok.text
        assert ok.json()["janela"] == ag.agent_id
        assert jwt.get_unverified_claims(ok.json()["access_token"])["janela"] == ag.agent_id
        cabecalho = {"Authorization": f"Bearer {ok.json()['access_token']}"}
        assert cliente.get("/api/v1/auth/me", headers=cabecalho).json()["id"] == uid
        assert cliente.get("/api/v1/automations", headers=cabecalho).status_code == 403  # só a janela desta máquina

        for errado in (token(aud="outro-aplicativo"), token(exp=int(time.time()) - 600), token(iss="https://login.microsoftonline.com/x/v2.0"),
                       token()[:-4] + "AAAA", "nao-e-um-jwt"):
            r = entrar({"id_token": errado, "janela": ag.agent_id})
            assert r.status_code == 401, r.text
        sem_vinculo = entrar({"id_token": token(oid=str(uuid.uuid4()), preferred_username="ninguem@teste.invalid"), "janela": ag.agent_id})
        assert sem_vinculo.status_code == 403 and sem_vinculo.json()["motivo"] == "sem_vinculo"
        assert entrar({"id_token": token(), "janela": "agt_nao_existe"}).status_code == 422
