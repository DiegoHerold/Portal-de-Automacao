"""Publicar automação (Fase 2, 09/12/2026): GitHub por token fine-grained e pasta local, pelo mesmo empacotador.

O GitHub é simulado por ``httpx.MockTransport``: nenhum teste fala com o GitHub de verdade. O projeto usado é o que o
``portal-automacoes nova`` gera, com lixo de verdade em volta (ambiente, .env, testes).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import shutil
import tarfile
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from infrastructure.config import get_settings
from infrastructure.github import client as github_client
from modules.catalog.infrastructure import rascunhos as rascunhos_do_catalogo
from modules.shared.infrastructure import sdk
from tests.db.semente import automacao

TOKEN = "github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUV"
OUTRO_TOKEN = "github_pat_11ZZZZZZZ0123456789_zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz"
COMMIT = "a" * 40
RASCUNHOS = "/api/v1/publicacao/rascunhos"
CONEXOES = "/api/v1/integrations/github"


def _projeto(raiz: Path, chave: str, versao: str = "1.0.0", extra: str = "") -> Path:
    sdk.pacote()
    from portal_automacoes.modelo import criar

    criar(raiz, nome="Robô de teste", id_=chave, python="3.12.10")
    manifesto = raiz / "automation.yaml"
    manifesto.write_text(manifesto.read_text(encoding="utf-8").replace("version: 0.1.0", f"version: {versao}"),
                         encoding="utf-8")
    (raiz / ".env").write_text("SENHA=nao-vai\n", encoding="utf-8")
    (raiz / ".venv").mkdir()
    (raiz / ".venv" / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
    (raiz / ".venv" / "lib.py").write_bytes(b"x" * 2000)
    if extra:
        (raiz / raiz.name.replace("-", "_") / "extra.py").write_text(extra, encoding="utf-8")
    return raiz


def _tarball(raiz: Path) -> bytes:
    memoria = io.BytesIO()
    with tarfile.open(fileobj=memoria, mode="w:gz") as tar:
        for caminho in sorted(raiz.rglob("*")):
            if caminho.is_file() and ".venv" not in caminho.parts:  # o Git não teria o ambiente
                tar.add(caminho, arcname=f"biason-robo-{COMMIT[:7]}/{caminho.relative_to(raiz).as_posix()}")
    return memoria.getvalue()


class GithubSimulado:
    def __init__(self) -> None:
        self.tarball = b""
        self.outros_tarballs: dict[str, bytes] = {}  # commit -> tar.gz, além do COMMIT
        self.arvore: dict[str, bytes] = {}  # a árvore do COMMIT: caminho -> conteúdo
        self.truncada = False
        self.falha_na_arvore: int | None = None
        self.chamadas: list[str] = []
        self.conta = "biason-ti"
        self.recusar_token = False  # o GitHub responde 401 (token vencido ou revogado)
        self.limite = False  # o GitHub responde 403 de limite de consultas

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.chamadas.append(f"{pedido.method} {pedido.url.path}")
        if self.limite:
            volta = str(int(datetime.now(UTC).timestamp()) + 600)
            return httpx.Response(403, json={"message": "API rate limit exceeded"},
                                  headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": volta})
        if self.recusar_token or pedido.headers.get("Authorization") not in (f"Bearer {TOKEN}", f"Bearer {OUTRO_TOKEN}"):
            return httpx.Response(401, json={"message": "Bad credentials"})
        if pedido.url.path == "/user":
            conta = self.conta if pedido.headers["Authorization"] == f"Bearer {TOKEN}" else "outra-conta"
            return httpx.Response(200, json={"login": conta, "type": "User"},
                                  headers={"github-authentication-token-expiration": "2027-03-01 12:00:00 UTC"})
        if pedido.url.path == "/user/repos":
            return httpx.Response(200, json=[{"id": 7, "owner": {"login": "biason"}, "name": "robo",
                                              "full_name": "biason/robo", "default_branch": "main", "private": True}])
        if pedido.url.path == "/repos/biason/robo/tags":
            return httpx.Response(200, json=[{"name": "v1.0.0", "commit": {"sha": COMMIT}}])
        if pedido.url.path in ("/repos/biason/robo/commits/main", "/repos/biason/robo/commits/v1.0.0"):
            return httpx.Response(200, json={"sha": COMMIT})
        if pedido.url.path == f"/repos/biason/robo/tarball/{COMMIT}":
            return httpx.Response(200, content=self.tarball)
        if pedido.url.path.startswith("/repos/biason/robo/tarball/"):
            outro = self.outros_tarballs.get(pedido.url.path.rsplit("/", 1)[1])
            if outro is not None:
                return httpx.Response(200, content=outro)
        if pedido.url.path == f"/repos/biason/robo/git/trees/{COMMIT}" and pedido.url.params.get("recursive") == "1":
            if self.falha_na_arvore:
                return httpx.Response(self.falha_na_arvore, json={"message": "Server Error"})
            pastas = {"/".join(c.split("/")[:fim]) for c in self.arvore for fim in range(1, c.count("/") + 1)}
            itens = [{"path": p, "type": "tree", "sha": "c" * 40, "mode": "040000"} for p in sorted(pastas)]
            itens += [{"path": c, "type": "blob", "sha": hashlib.sha1(b).hexdigest(), "size": len(b), "mode": "100644"}
                      for c, b in sorted(self.arvore.items())]
            return httpx.Response(200, json={"sha": COMMIT, "tree": itens, "truncated": self.truncada})
        if pedido.url.path.startswith("/repos/biason/robo/contents/") and pedido.url.params.get("ref") == COMMIT:
            conteudo = self.arvore.get(pedido.url.path.removeprefix("/repos/biason/robo/contents/"))
            if conteudo is not None:
                return httpx.Response(200, json={"type": "file", "encoding": "base64",
                                                 "content": base64.b64encode(conteudo).decode()})
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch):
    simulado = GithubSimulado()
    monkeypatch.setattr(github_client, "TRANSPORTE", httpx.MockTransport(simulado))
    # O simulador troca o conteúdo do mesmo commit entre um passo e outro (o GitHub de verdade nunca faz isso): sem
    # guardar o commit baixado, salvo no teste que confere exatamente isso.
    monkeypatch.setattr(rascunhos_do_catalogo, "TARBALL_GUARDADO_S", 0)
    get_settings.cache_clear()
    yield simulado
    get_settings.cache_clear()


@pytest.fixture
def administrador(cliente, monkeypatch):
    from modules.access.api.dependencies import get_current_user

    usuario = cliente.app.dependency_overrides[get_current_user]()
    usuario.email = "admin@portal.local"
    monkeypatch.setitem(cliente.app.dependency_overrides, get_current_user, lambda: usuario)
    return usuario


def _categoria(sessao) -> int:
    _, base = automacao(sessao)
    return sessao.execute(text(
        "SELECT category_id FROM automations WHERE id = (SELECT automation_id FROM automation_versions WHERE id = :v)"),
        {"v": base}).scalar_one()


def _conectar(cliente) -> dict:
    r = cliente.post(f"{CONEXOES}/token", json={"nome": "Automações da Biason", "token": TOKEN})
    assert r.status_code == 201, r.text
    assert TOKEN not in r.text
    return r.json()


# -- conexões por token -------------------------------------------------------------------------------------------------
def test_conexao_por_token_confere_troca_e_desativa_sem_mostrar_o_token(cliente, github, sessao) -> None:
    classico = cliente.post(f"{CONEXOES}/token", json={"nome": "x", "token": "ghp_" + "a" * 36})
    assert classico.status_code == 422 and "fine-grained" in classico.json()["error"]["message"]
    assert cliente.post(f"{CONEXOES}/token", json={"nome": "x", "token": "github_pat_errado"}).status_code == 422

    conexao = _conectar(cliente)
    assert conexao["auth_kind"] == "token" and conexao["account_login"] == "biason-ti"
    assert conexao["situacao"] == "ativa" and conexao["validacao"] == "ok"
    assert conexao["token_expira_em"].startswith("2027-03-01")
    sessao.expire_all()
    (cifrado,) = sessao.execute(text("SELECT access_token_encrypted FROM github_integrations WHERE id = :i"),
                                {"i": conexao["id"]}).one()
    assert TOKEN not in cifrado

    assert cliente.post(f"{CONEXOES}/{conexao['id']}/testar").json()["validacao"] == "ok"
    outra = cliente.put(f"{CONEXOES}/{conexao['id']}/token", json={"token": OUTRO_TOKEN})
    assert outra.status_code == 422 and "outra-conta" in outra.json()["error"]["message"]
    trocada = cliente.put(f"{CONEXOES}/{conexao['id']}/token", json={"token": TOKEN})
    assert trocada.status_code == 200 and trocada.json()["id"] == conexao["id"]

    assert cliente.get(f"{CONEXOES}/{conexao['id']}/repositories/biason/robo/tags").json() == [
        {"nome": "v1.0.0", "commit": COMMIT}]
    assert cliente.post(f"{CONEXOES}/{conexao['id']}/desativar").json()["situacao"] == "desativada"
    assert cliente.get(f"{CONEXOES}/{conexao['id']}/repositories").status_code == 409
    assert cliente.post(f"{CONEXOES}/{conexao['id']}/reativar").json()["situacao"] == "ativa"
    lista = cliente.get(CONEXOES)
    assert TOKEN not in lista.text and any(c["nome"] == "Automações da Biason" for c in lista.json())


# -- GitHub --------------------------------------------------------------------------------------------------------------
def test_publica_do_github_o_commit_exato_e_nao_duplica(cliente, github, sessao, administrador, tmp_path) -> None:
    categoria = _categoria(sessao)
    chave = f"robo.github.{categoria}"
    github.tarball = _tarball(_projeto(tmp_path / "robo", chave))
    conexao = _conectar(cliente)

    r = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason", "repositorio": "robo",
                                                   "referencia": "main", "tipo": "ramo"})
    assert r.status_code == 201, r.text
    rascunho = r.json()
    relatorio = rascunho["relatorio"]
    assert rascunho["situacao"] == "pronto", relatorio["pendencias"]
    assert rascunho["commit"] == COMMIT and rascunho["chave"] == chave and rascunho["versao"] == "1.0.0"
    assert rascunho["caminho"] == ""  # a raiz do repositório
    incluidos = [a["caminho"] for a in relatorio["incluidos"]["lista"]]
    assert "automation.yaml" in incluidos and ".python-version" in incluidos
    assert not any(c.startswith(("tests/", ".env")) for c in incluidos)
    assert {e["caminho"] for e in relatorio["sensiveis"]} == {".env"}
    assert relatorio["pacote"]["sha256"] and relatorio["automacao_existente"] is None
    assert all("impacto" in p for p in relatorio["pendencias"])
    assert TOKEN not in r.text

    publicada = cliente.post(f"{RASCUNHOS}/{rascunho['id']}/publicar", json={"category_id": categoria})
    assert publicada.status_code == 200, publicada.text
    versao = publicada.json()["automation_version_id"]
    sessao.expire_all()
    linha = sessao.execute(text(
        "SELECT v.source_commit_sha, p.sha256, p.conteudo_sha256, p.manifesto_de_publicacao, o.object_key"
        " FROM automation_versions v JOIN automation_packages p ON p.id = v.package_id"
        " JOIN stored_objects o ON o.id = p.stored_object_id WHERE v.id = :v"), {"v": versao}).one()
    assert linha.source_commit_sha == COMMIT
    assert linha.object_key == f"conteudo/{linha.sha256[:2]}/{linha.sha256}.zip"
    assert linha.conteudo_sha256 == relatorio["pacote"]["conteudo_sha256"]
    assert linha.manifesto_de_publicacao["origem"]["commit"] == COMMIT
    assert linha.manifesto_de_publicacao["origem"]["caminho"] == ""
    assert {a["caminho"] for a in linha.manifesto_de_publicacao["arquivos"]} == set(incluidos)
    from infrastructure.storage import get_package_storage

    guardado = get_package_storage().open_local_path(get_settings().packages_bucket_name, linha.object_key).read_bytes()
    assert hashlib.sha256(guardado).hexdigest() == linha.sha256
    assert not (Path(get_settings().publicacao_rascunhos_path) / rascunho["id"]).exists()  # a pasta some ao publicar

    # O mesmo commit de novo: o mesmo conteúdo, nada a publicar (e nenhuma versão nova).
    de_novo = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason",
                                                         "repositorio": "robo", "referencia": "v1.0.0", "tipo": "tag"})
    existente = de_novo.json()["relatorio"]["versao_existente"]
    assert (existente["id"], existente["mesmo_conteudo"], existente["substituivel"]) == (versao, True, False)
    repetida = cliente.post(f"{RASCUNHOS}/{de_novo.json()['id']}/publicar", json={})
    assert repetida.json() == {"automation_version_id": versao, "automation_id": publicada.json()["automation_id"], "ja_existia": True}

    # A versão entrou no catálogo esperando assinatura (sem runtime no catálogo, nem a primeira vira "published"): é
    # ela que Requisitos mostra, e não "nenhuma versão publicada" (15/12/2026).
    automacao = publicada.json()["automation_id"]
    assert sessao.execute(text("SELECT status FROM automation_versions WHERE id = :v"), {"v": versao}).scalar_one() == "ready"
    # O cartão do Catálogo (16/12/2026): de onde vem e a versão, sem perguntar nada ao GitHub.
    github.chamadas.clear()
    cartao = next(c for c in cliente.get("/api/v1/automations/catalogo").json() if c["automation_id"] == automacao)
    assert (cartao["origem"], cartao["repositorio"], cartao["versao"], cartao["versao_publicada"],
            cartao["atualizacao_disponivel"]) == ("github", "biason/robo", "1.0.0", False, False)
    assert github.chamadas == []
    requisitos = cliente.get(f"/api/v1/automations/{automacao}/requisitos")
    assert requisitos.status_code == 200, requisitos.text
    assert requisitos.json()["versao"] == {"id": versao, "versao": "1.0.0"}

    # Mesma versão, outro conteúdo, e nada usou a versão ainda (sem assinatura, envio nem execução): o conteúdo novo
    # toma o lugar dela, sem pedir para subir o número; a anterior fica no histórico, bloqueada.
    github.tarball = _tarball(_projeto(tmp_path / "robo2", chave, extra="X = 2\n"))
    mudou = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason",
                                                       "repositorio": "robo", "referencia": "main", "tipo": "ramo"}).json()
    assert mudou["situacao"] == "pronto", mudou["relatorio"]["pendencias"]
    assert mudou["relatorio"]["versao_existente"]["substituivel"] is True
    aviso = next(p for p in mudou["relatorio"]["pendencias"] if p["codigo"] == "VERSAO_SERA_SUBSTITUIDA")
    assert aviso["gravidade"] == "aviso" and "ainda não foi assinada" in aviso["mensagem"]
    trocada = cliente.post(f"{RASCUNHOS}/{mudou['id']}/publicar", json={})
    assert trocada.status_code == 200, trocada.text
    nova = trocada.json()["automation_version_id"]
    assert nova != versao and trocada.json()["ja_existia"] is False
    sessao.expire_all()
    versoes = dict(sessao.execute(text("SELECT v.version, v.status FROM automation_versions v"
                                       " JOIN automations a ON a.id = v.automation_id WHERE a.key = :k"), {"k": chave}).all())
    assert versoes == {"1.0.0": "ready", f"1.0.0+substituida.{versao}": "blocked"}
    assert cliente.get(f"/api/v1/automations/{automacao}/requisitos").json()["versao"]["id"] == nova
    assert sessao.execute(text("SELECT count(*) FROM audit_events WHERE action = 'automation_version.replaced'"
                               " AND resource_id = :v"), {"v": str(versao)}).scalar_one() == 1

    # Usada (aqui, depreciada), a versão não muda mais: erro, com o próximo número sugerido.
    sessao.execute(text("UPDATE automation_versions SET status = 'deprecated' WHERE id = :v"), {"v": nova})
    sessao.commit()
    github.tarball = _tarball(_projeto(tmp_path / "robo3", chave, extra="X = 3\n"))
    presa = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason",
                                                       "repositorio": "robo", "referencia": "main", "tipo": "ramo"}).json()
    assert presa["situacao"] == "com_pendencias"
    erro = presa["relatorio"]["pendencias"][0]
    assert erro["codigo"] == "VERSAO_JA_PUBLICADA" and "foi bloqueada ou depreciada" in erro["mensagem"]
    assert erro["sugestao"] == "mude o version no automation.yaml para 1.0.1"
    assert cliente.post(f"{RASCUNHOS}/{presa['id']}/publicar", json={}).status_code == 409
    assert sessao.execute(text("SELECT count(*) FROM automation_versions v JOIN automations a ON a.id = v.automation_id"
                               " WHERE a.key = :k"), {"k": chave}).scalar_one() == 2


class _IndiceSimulado:
    """O PyPI (API simples em JSON) em memória: nenhum teste busca wheel de verdade."""

    def __init__(self) -> None:
        self.projetos: dict[str, list[dict]] = {}
        self.arquivos: dict[str, bytes] = {}

    def wheel(self, nome: str, versao: str, tag: str = "py3-none-any") -> str:
        memoria = io.BytesIO()
        with zipfile.ZipFile(memoria, "w") as zf:
            zf.writestr(f"{nome}-{versao}.dist-info/METADATA", f"Metadata-Version: 2.1\nName: {nome}\nVersion: {versao}\n")
        arquivo = f"{nome}-{versao}-{tag}.whl"
        url = f"https://arquivos.invalid/{arquivo}"
        self.arquivos[url] = memoria.getvalue()
        sha = hashlib.sha256(memoria.getvalue()).hexdigest()
        self.projetos.setdefault(nome, []).append({"filename": arquivo, "url": url, "hashes": {"sha256": sha}})
        return sha

    def __call__(self, pedido, timeout: float = 0):  # noqa: ARG002 - o urlopen
        url = pedido.full_url
        if url.startswith(get_settings().python_indice_url):
            projeto = url.rstrip("/").rsplit("/", 1)[1]
            corpo = json.dumps({"name": projeto, "files": self.projetos.get(projeto, [])}).encode()
        else:
            corpo = self.arquivos[url]
        return contextlib.closing(io.BytesIO(corpo))


@pytest.fixture(autouse=True)
def _indice_com_o_que_o_sdk_pede(monkeypatch) -> None:
    """Todo pacote Python leva o SDK do Portal, que pede o jsonschema. Quem testa dependências troca o índice."""
    from modules.catalog.infrastructure import rascunhos

    indice = _IndiceSimulado()
    indice.wheel("jsonschema", "4.26.0")
    monkeypatch.setattr(rascunhos, "ABRIR_INDICE", indice)


def test_publica_do_github_com_as_wheels_que_o_portal_busca(cliente, github, sessao, administrador, tmp_path,
                                                             monkeypatch) -> None:
    from modules.catalog.infrastructure import rascunhos

    indice = _IndiceSimulado()
    sha_yaml = indice.wheel("pyyaml", "6.0.3", "cp312-cp312-win_amd64")
    indice.wheel("pyyaml", "6.0.3", "cp312-cp312-manylinux_2_17_x86_64")
    indice.wheel("jsonschema", "4.26.0")
    monkeypatch.setattr(rascunhos, "ABRIR_INDICE", indice)
    categoria = _categoria(sessao)
    chave = f"robo.dependencias.{categoria}"
    raiz = _projeto(tmp_path / "robo", chave)
    versao_do_sdk = sdk.dependencias().versao_do_sdk_em(sdk.PASTA_DO_SDK)
    (raiz / "requirements.txt").write_text(f"pyyaml==6.0.3\nportal-automacoes-sdk=={versao_do_sdk}\n", encoding="utf-8")
    github.tarball = _tarball(raiz)
    conexao = _conectar(cliente)

    r = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason", "repositorio": "robo",
                                                   "referencia": "main", "tipo": "ramo"})
    assert r.status_code == 201, r.text
    relatorio = r.json()["relatorio"]
    assert r.json()["situacao"] == "pronto", relatorio["pendencias"]
    assert {d["nome"]: (d["versao"], d["fonte"], d["pedida"]) for d in relatorio["dependencias"]} == {
        "pyyaml": ("6.0.3", "indice", True), "portal-automacoes-sdk": (versao_do_sdk, "sdk", True),
        "jsonschema": ("4.26.0", "indice", False)}
    assert [p["codigo"] for p in relatorio["pendencias"] if p["codigo"].startswith("DEPENDENCIA")] == [
        "DEPENDENCIA_ACRESCENTADA"]
    incluidos = {a["caminho"] for a in relatorio["incluidos"]["lista"]}
    assert "wheels/pyyaml-6.0.3-cp312-cp312-win_amd64.whl" in incluidos and "requirements.txt" in incluidos

    publicada = cliente.post(f"{RASCUNHOS}/{r.json()['id']}/publicar", json={"category_id": categoria})
    assert publicada.status_code == 200, publicada.text
    sessao.expire_all()
    object_key = sessao.execute(text(
        "SELECT o.object_key FROM automation_versions v JOIN automation_packages p ON p.id = v.package_id"
        " JOIN stored_objects o ON o.id = p.stored_object_id WHERE v.id = :v"),
        {"v": publicada.json()["automation_version_id"]}).scalar_one()
    from infrastructure.storage import get_package_storage

    caminho = get_package_storage().open_local_path(get_settings().packages_bucket_name, object_key)
    with zipfile.ZipFile(caminho) as zf:
        requisitos = zf.read("requirements.txt").decode()
        wheels = sorted(n for n in zf.namelist() if n.startswith("wheels/"))
        assert wheels == ["wheels/jsonschema-4.26.0-py3-none-any.whl",
                          f"wheels/portal_automacoes_sdk-{versao_do_sdk}-py3-none-any.whl",
                          "wheels/pyyaml-6.0.3-cp312-cp312-win_amd64.whl"]
        assert hashlib.sha256(zf.read(wheels[2])).hexdigest() == sha_yaml
    boas, ruins = sdk.pacote().dependencias_fixadas(requisitos)  # o formato que o Agent instala
    assert not ruins and {(nome, versao) for nome, versao, _ in boas} == {
        ("pyyaml", "6.0.3"), ("jsonschema", "4.26.0"), ("portal_automacoes_sdk", versao_do_sdk)}
    assert f"--hash=sha256:{sha_yaml}" in requisitos


@pytest.mark.parametrize("requisitos", [None, "pyyaml==6.0.3\n"])
def test_o_pacote_leva_o_sdk_do_portal_mesmo_sem_a_linha(cliente, github, sessao, administrador, tmp_path, monkeypatch,
                                                          requisitos) -> None:
    """Sem o SDK no pacote, a máquina não roda nada da automação ("No module named portal_automacoes")."""
    from modules.catalog.infrastructure import rascunhos

    indice = _IndiceSimulado()
    indice.wheel("pyyaml", "6.0.3", "cp312-cp312-win_amd64")
    indice.wheel("jsonschema", "4.26.0")
    monkeypatch.setattr(rascunhos, "ABRIR_INDICE", indice)
    raiz = _projeto(tmp_path / "robo", f"robo.sem_sdk.{_categoria(sessao)}")
    if requisitos is not None:
        (raiz / "requirements.txt").write_text(requisitos, encoding="utf-8")
    github.tarball = _tarball(raiz)
    conexao = _conectar(cliente)
    r = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason", "repositorio": "robo",
                                                   "referencia": "main", "tipo": "ramo"})
    assert r.status_code == 201, r.text
    relatorio = r.json()["relatorio"]
    assert r.json()["situacao"] == "pronto", relatorio["pendencias"]
    versao = sdk.dependencias().versao_do_sdk_em(sdk.PASTA_DO_SDK)
    assert {(d["nome"], d["versao"], d["fonte"]) for d in relatorio["dependencias"]} >= {("portal-automacoes-sdk", versao, "sdk")}
    incluidos = {a["caminho"] for a in relatorio["incluidos"]["lista"]}
    assert {"requirements.txt", f"wheels/portal_automacoes_sdk-{versao}-py3-none-any.whl"} <= incluidos


def test_dependencia_com_faixa_ou_sem_wheel_impede_publicar(cliente, github, sessao, administrador, tmp_path,
                                                             monkeypatch) -> None:
    from modules.catalog.infrastructure import rascunhos

    indice = _IndiceSimulado()
    indice.wheel("so-linux", "1.0", "cp312-cp312-manylinux_2_17_x86_64")
    monkeypatch.setattr(rascunhos, "ABRIR_INDICE", indice)
    raiz = _projeto(tmp_path / "robo", f"robo.sem_wheel.{_categoria(sessao)}")
    conexao = _conectar(cliente)
    corpo = {"conexao_id": conexao["id"], "dono": "biason", "repositorio": "robo", "referencia": "main", "tipo": "ramo"}
    for requisitos, codigo in (("pyyaml>=6\n", "DEPENDENCIA_SEM_VERSAO_EXATA"), ("so-linux==1.0\n", "DEPENDENCIA_SEM_WHEEL")):
        (raiz / "requirements.txt").write_text(requisitos, encoding="utf-8")
        github.tarball = _tarball(raiz)
        r = cliente.post(f"{RASCUNHOS}/github", json=corpo)
        assert r.status_code == 201 and r.json()["situacao"] == "com_pendencias", r.text
        assert codigo in [p["codigo"] for p in r.json()["relatorio"]["pendencias"]]
        assert r.json()["relatorio"]["pacote"] is None


def test_pacote_leva_a_descricao_da_automacao_em_json(cliente, github, sessao, administrador, tmp_path) -> None:
    """Fase 4: o automation.yaml interpretado vai no pacote em .portal/automacao.json (o Agent não lê YAML), com hash
    no manifesto de publicação como qualquer arquivo; o que o projeto trouxe com esse nome é trocado, com aviso."""
    import yaml

    categoria = _categoria(sessao)
    chave = f"robo.descricao.{categoria}"
    raiz = _projeto(tmp_path / "robo", chave)
    (raiz / ".portal").mkdir()
    (raiz / ".portal" / "automacao.json").write_text('{"configuracao": []}', encoding="utf-8")
    github.tarball = _tarball(raiz)
    conexao = _conectar(cliente)

    r = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason", "repositorio": "robo",
                                                   "referencia": "main", "tipo": "ramo"})
    assert r.status_code == 201, r.text
    assert r.json()["situacao"] == "pronto", r.json()["relatorio"]["pendencias"]
    avisos = [p for p in r.json()["relatorio"]["pendencias"] if p["codigo"] == "DESCRICAO_SUBSTITUIDA"]
    assert [(p["gravidade"], p["arquivo"]) for p in avisos] == [("aviso", ".portal/automacao.json")]
    assert ".portal/automacao.json" in {a["caminho"] for a in r.json()["relatorio"]["incluidos"]["lista"]}

    publicada = cliente.post(f"{RASCUNHOS}/{r.json()['id']}/publicar", json={"category_id": categoria})
    assert publicada.status_code == 200, publicada.text
    sessao.expire_all()
    linha = sessao.execute(text(
        "SELECT v.manifest, p.manifesto_de_publicacao, o.object_key FROM automation_versions v"
        " JOIN automation_packages p ON p.id = v.package_id JOIN stored_objects o ON o.id = p.stored_object_id"
        " WHERE v.id = :v"), {"v": publicada.json()["automation_version_id"]}).one()
    from infrastructure.storage import get_package_storage

    caminho = get_package_storage().open_local_path(get_settings().packages_bucket_name, linha.object_key)
    with zipfile.ZipFile(caminho) as zf:
        gerado = zf.read(".portal/automacao.json")
        lido_do_pacote = yaml.safe_load(zf.read("automation.yaml").decode("utf-8"))
    assert gerado == json.dumps(lido_do_pacote, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    descricao = json.loads(gerado)
    assert descricao == linha.manifest  # o mesmo que o Portal guardou da versão
    assert descricao["configuracao"][0]["chave"] == "pasta_de_trabalho" and "schema_version" in descricao
    registro = next(a for a in linha.manifesto_de_publicacao["arquivos"] if a["caminho"] == ".portal/automacao.json")
    assert registro["sha256"] == hashlib.sha256(gerado).hexdigest() and registro["tamanho"] == len(gerado)


def test_github_recusa_referencia_estranha_e_conexao_desativada(cliente, github) -> None:
    conexao = _conectar(cliente)
    corpo = {"conexao_id": conexao["id"], "dono": "biason", "repositorio": "robo", "referencia": "../main", "tipo": "ramo"}
    assert cliente.post(f"{RASCUNHOS}/github", json=corpo).status_code == 422
    corpo.update(referencia="abc", tipo="commit")
    assert cliente.post(f"{RASCUNHOS}/github", json=corpo).status_code == 422
    cliente.post(f"{CONEXOES}/{conexao['id']}/desativar")
    corpo.update(referencia="main", tipo="ramo")
    assert cliente.post(f"{RASCUNHOS}/github", json=corpo).status_code == 409


def test_github_recusa_repositorio_que_aberto_passa_do_limite(cliente, github, monkeypatch, tmp_path) -> None:
    raiz = _projeto(tmp_path / "biason-robo", "biason.robo_grande")
    (raiz / "zeros.bin").write_bytes(bytes(2 * 1024 * 1024))  # comprime para quase nada
    github.tarball = _tarball(raiz)
    assert len(github.tarball) < 1024 * 1024
    conexao = _conectar(cliente)
    pasta = Path(get_settings().publicacao_rascunhos_path)
    antes = set(pasta.iterdir()) if pasta.exists() else set()
    monkeypatch.setenv("GITHUB_EXTRAIDO_MAX_MB", "1")
    get_settings.cache_clear()
    try:
        r = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason", "repositorio": "robo",
                                                     "referencia": "main", "tipo": "ramo"})
    finally:
        monkeypatch.delenv("GITHUB_EXTRAIDO_MAX_MB")
        get_settings.cache_clear()
    assert r.status_code == 413, r.text
    assert "1 MB depois de aberto" in r.json()["error"]["message"]
    assert (set(pasta.iterdir()) if pasta.exists() else set()) == antes  # nada fica no disco


# -- as automações de um commit (10/12/2026) ------------------------------------------------------------------------------
AUTOMACOES = f"{RASCUNHOS}/github/automacoes"


def _manifesto(chave: str, nome: str = "Robô", versao: str = "1.0.0") -> bytes:
    return f"schema_version: '1.2'\nid: {chave}\nname: {nome}\nversion: {versao}\n".encode()


def _origem(conexao: dict, repositorio: str = "robo") -> dict:
    return {"conexao_id": conexao["id"], "dono": "biason", "repositorio": repositorio, "referencia": "main",
            "tipo": "ramo"}


def _rascunhos_no_banco(sessao) -> int:
    sessao.expire_all()
    return sessao.execute(text("SELECT count(*) FROM catalogo_rascunhos_de_publicacao")).scalar_one()


def test_automacoes_do_commit_com_o_automation_yaml_na_raiz(cliente, github, sessao) -> None:
    conexao = _conectar(cliente)
    github.arvore = {"automation.yaml": _manifesto("robo.so_raiz", "Robô da raiz", "0.3.0"), "README.md": b"# robo\n",
                     "robo/main.py": b"print(1)\n"}
    antes = _rascunhos_no_banco(sessao)
    github.chamadas.clear()

    r = cliente.post(AUTOMACOES, json=_origem(conexao))
    assert r.status_code == 200, r.text
    assert r.json() == {"commit": COMMIT, "truncado": False, "automacoes": [
        {"caminho": "", "chave": "robo.so_raiz", "nome": "Robô da raiz", "versao": "0.3.0", "erro": None,
         "automacao_existente": None}]}
    assert TOKEN not in r.text
    # Só a árvore do commit e o automation.yaml saem do GitHub; nada é baixado nem gravado.
    assert not any("/tarball/" in c for c in github.chamadas)
    assert [c for c in github.chamadas if "/contents/" in c] == ["GET /repos/biason/robo/contents/automation.yaml"]
    assert _rascunhos_no_banco(sessao) == antes


def test_automacoes_do_commit_varias_sem_os_ambientes_com_erro_e_apagada(cliente, github, sessao) -> None:
    automation_id, _ = automacao(sessao)
    chave_apagada = f"robo.apagado.descoberta.{automation_id}"
    sessao.execute(text("UPDATE automations SET key = :k, status = 'archived', is_active = false WHERE id = :a"),
                   {"k": chave_apagada, "a": automation_id})
    sessao.commit()
    nome = sessao.execute(text("SELECT name FROM automations WHERE id = :a"), {"a": automation_id}).scalar_one()
    conexao = _conectar(cliente)
    github.arvore = {
        "automation.yaml": _manifesto(chave_apagada, "Folha"),
        "robos/nfe/automation.yaml": b"automation:\n  id: robo.nfe\n  name: NF-e\n  version: 2.1.0\n",
        "robos/nfe/main.py": b"print(1)\n",
        "robos/com-erro/automation.yaml": b"id: robo.erro\nname: [sem fechar\n",
        "robos/sem-id/automation.yaml": b"name: Sem id\nversion: 1.0.0\n",
        # Pastas que nunca entram num pacote: o automation.yaml de dentro não é uma automação do repositório.
        ".venv/Lib/site-packages/pacote/automation.yaml": _manifesto("nao.aparece.venv"),
        "ambiente/pyvenv.cfg": b"home = C:\\Python312\n",
        "ambiente/Lib/site-packages/x/automation.yaml": _manifesto("nao.aparece.ambiente"),
        "node_modules/x/automation.yaml": _manifesto("nao.aparece.node"),
        "robos/nfe/__pycache__/automation.yaml": _manifesto("nao.aparece.cache"),
    }

    r = cliente.post(AUTOMACOES, json=_origem(conexao))
    assert r.status_code == 200, r.text
    automacoes = r.json()["automacoes"]
    assert [a["caminho"] for a in automacoes] == ["", "robos/com-erro", "robos/nfe", "robos/sem-id"]
    assert "nao.aparece" not in r.text
    raiz, com_erro, nfe, sem_id = automacoes
    assert (raiz["chave"], raiz["erro"]) == (chave_apagada, None)
    assert raiz["automacao_existente"] == {"id": automation_id, "nome": nome, "arquivada": True}
    assert (com_erro["chave"], com_erro["nome"], com_erro["versao"], com_erro["automacao_existente"]) == (
        None, None, None, None)
    assert com_erro["erro"].startswith("o automation.yaml não é um YAML válido")
    assert nfe == {"caminho": "robos/nfe", "chave": "robo.nfe", "nome": "NF-e", "versao": "2.1.0", "erro": None,
                   "automacao_existente": None}
    assert (sem_id["chave"], sem_id["nome"]) == (None, "Sem id") and "id" in sem_id["erro"]
    assert r.json()["truncado"] is False


def test_automacoes_do_commit_recusas_e_arvore_cortada(cliente, github) -> None:
    conexao = _conectar(cliente)
    r = cliente.post(AUTOMACOES, json=_origem(conexao, "outro"))  # o GitHub responde 404
    assert r.status_code == 422
    assert r.json()["error"]["message"].startswith("O token desta conexão não vê este repositório ou esta referência")
    assert r.json()["error"]["code"] == "GITHUB_SEM_ACESSO"
    assert cliente.post(AUTOMACOES, json={**_origem(conexao), "referencia": "../main"}).status_code == 422
    github.falha_na_arvore = 503
    assert cliente.post(AUTOMACOES, json=_origem(conexao)).status_code == 502
    github.falha_na_arvore = None
    github.truncada = True
    github.arvore = {"automation.yaml": _manifesto("robo.cortado")}
    r = cliente.post(AUTOMACOES, json=_origem(conexao))
    assert r.status_code == 200 and r.json()["truncado"] is True
    assert [a["chave"] for a in r.json()["automacoes"]] == ["robo.cortado"]


def test_procura_guarda_o_que_nao_muda_e_atualizar_le_o_commit_de_novo(cliente, github) -> None:
    """ADR-077: a segunda procura vem da memória curta (nada vai ao GitHub); ``atualizar`` lê só o commit mais novo
    do ramo, e a árvore e os arquivos do mesmo commit continuam vindo da memória."""
    conexao = _conectar(cliente)
    github.arvore = {f"{p}/automation.yaml": _manifesto(f"robo.{p}") for p in ("a", "b", "c", "d")}
    github.chamadas.clear()
    primeira = cliente.post(AUTOMACOES, json=_origem(conexao))
    assert primeira.status_code == 200, primeira.text
    assert [a["chave"] for a in primeira.json()["automacoes"]] == ["robo.a", "robo.b", "robo.c", "robo.d"]
    assert sorted(c for c in github.chamadas if "/contents/" in c) == [
        f"GET /repos/biason/robo/contents/{p}/automation.yaml" for p in ("a", "b", "c", "d")]

    github.chamadas.clear()
    segunda = cliente.post(AUTOMACOES, json=_origem(conexao))
    assert segunda.json() == primeira.json()
    assert github.chamadas == []

    terceira = cliente.post(AUTOMACOES, json={**_origem(conexao), "atualizar": True})
    assert terceira.json() == primeira.json()
    assert github.chamadas == ["GET /repos/biason/robo/commits/main"]


def test_conferir_varias_automacoes_do_mesmo_commit_baixa_o_commit_uma_vez(cliente, github, tmp_path, monkeypatch) -> None:
    """ADR-077: o repositório baixado num commit exato fica 15 min para as outras automações do mesmo commit."""
    monkeypatch.setattr(rascunhos_do_catalogo, "TARBALL_GUARDADO_S", 900)
    mono = tmp_path / "mono"
    _projeto(mono / "robo-a", "robo.mesmo_commit_a")
    _projeto(mono / "robo-b", "robo.mesmo_commit_b")
    github.tarball = _tarball(mono)
    conexao = _conectar(cliente)
    github.chamadas.clear()
    corpo = {**_origem(conexao), "commit": COMMIT}
    for pasta in ("robo-a", "robo-b"):
        r = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "caminho": pasta})
        assert r.status_code == 201, r.text
        assert r.json()["caminho"] == pasta
    assert [c for c in github.chamadas if "/tarball/" in c] == [f"GET /repos/biason/robo/tarball/{COMMIT}"]
    guardados = list((Path(get_settings().publicacao_rascunhos_path) / "_commits").iterdir())
    assert len(guardados) == 1 and guardados[0].suffixes == [".tar", ".gz"]  # nada pela metade, nenhum token no nome
    assert TOKEN not in guardados[0].name


def test_recusas_do_github_nao_tiram_a_pessoa_do_portal_e_dizem_o_que_fazer(cliente, github) -> None:
    conexao = _conectar(cliente)
    repositorios = f"/api/v1/integrations/github/{conexao['id']}/repositories"
    github.recusar_token = True
    for r in (cliente.post(AUTOMACOES, json=_origem(conexao)), cliente.get(repositorios)):
        # 401 seria "a sua sessão no Portal venceu": vira 422 com o código, e a frase leva às Integrações.
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "GITHUB_TOKEN_RECUSADO"
        assert "Configurações › Integrações" in r.json()["error"]["message"]
    github.recusar_token = False
    github.limite = True
    r = cliente.get(repositorios)
    assert r.status_code == 429 and r.json()["error"]["code"] == "GITHUB_LIMITE"
    assert "Volta em 10 minutos" in r.json()["error"]["message"]
    r = cliente.post(AUTOMACOES, json=_origem(conexao))
    assert r.status_code == 429 and r.json()["error"]["code"] == "GITHUB_LIMITE"
    github.limite = False

    # Recusa não fica na memória; a resposta boa fica, e ?atualizar=1 pergunta de novo.
    assert cliente.get(repositorios).json()[0]["full_name"] == "biason/robo"
    github.chamadas.clear()
    assert cliente.get(repositorios).status_code == 200 and github.chamadas == []
    assert cliente.get(f"{repositorios}?atualizar=1").status_code == 200 and github.chamadas == ["GET /user/repos"]
    ramos = f"{repositorios}/biason/robo/tags"
    assert cliente.get(ramos).json() == [{"nome": "v1.0.0", "commit": COMMIT}]


def test_rascunho_de_uma_pasta_leva_so_ela_e_guarda_o_caminho(cliente, github, sessao, administrador, tmp_path,
                                                               monkeypatch) -> None:
    categoria = _categoria(sessao)
    chave_a, chave_b = f"robo.pasta_a.{categoria}", f"robo.pasta_b.{categoria}"
    mono = tmp_path / "mono"
    _projeto(mono / "robo-a", chave_a)
    _projeto(mono / "robo-b", chave_b)
    (mono / "robo-b" / "zeros.bin").write_bytes(bytes(2 * 1024 * 1024))
    (mono / "docs").mkdir()
    (mono / "docs" / "leia.md").write_text("# docs\n", encoding="utf-8")
    github.tarball = _tarball(mono)
    conexao = _conectar(cliente)
    corpo = _origem(conexao)

    # O limite vale para a pasta escolhida: os 2 MB da outra automação nem saem do tar.
    monkeypatch.setenv("GITHUB_EXTRAIDO_MAX_MB", "1")
    get_settings.cache_clear()
    try:
        r = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "caminho": "robo-a"})
        grande = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "caminho": "robo-b"})
    finally:
        monkeypatch.delenv("GITHUB_EXTRAIDO_MAX_MB")
        get_settings.cache_clear()
    assert grande.status_code == 413 and "A pasta robo-b passa de 1 MB" in grande.json()["error"]["message"]
    assert r.status_code == 201, r.text
    rascunho = r.json()
    assert rascunho["situacao"] == "pronto", rascunho["relatorio"]["pendencias"]
    assert (rascunho["caminho"], rascunho["chave"], rascunho["commit"]) == ("robo-a", chave_a, COMMIT)
    incluidos = {a["caminho"] for a in rascunho["relatorio"]["incluidos"]["lista"]}
    assert "automation.yaml" in incluidos  # a pasta virou a raiz do pacote
    assert not any(c.startswith(("robo-a/", "robo-b/")) or c in ("zeros.bin", "docs/leia.md") for c in incluidos)
    do_portal = {c for c in incluidos if c in (".portal/automacao.json", "requirements.txt") or c.startswith("wheels/")}
    assert all((mono / "robo-a" / c).is_file() for c in incluidos - do_portal)
    assert cliente.get(f"{RASCUNHOS}/{rascunho['id']}").json()["caminho"] == "robo-a"

    publicada = cliente.post(f"{RASCUNHOS}/{rascunho['id']}/publicar", json={"category_id": categoria})
    assert publicada.status_code == 200, publicada.text
    sessao.expire_all()
    linha = sessao.execute(text(
        "SELECT s.automation_path, s.manifest_path, s.workspace_path, v.source_path, p.manifesto_de_publicacao"
        " FROM automation_versions v JOIN automation_sources s ON s.id = v.source_id"
        " JOIN automation_packages p ON p.id = v.package_id WHERE v.id = :v"),
        {"v": publicada.json()["automation_version_id"]}).one()
    assert (linha.automation_path, linha.manifest_path, linha.workspace_path, linha.source_path) == (
        "robo-a", "robo-a/automation.yaml", None, "robo-a")
    assert linha.manifesto_de_publicacao["origem"]["caminho"] == "robo-a"
    assert {a["caminho"] for a in linha.manifesto_de_publicacao["arquivos"]} == incluidos

    # Pasta sem automation.yaml, ou que não existe no commit: o mesmo relatório que a raiz daria.
    sem_manifesto = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "caminho": "docs"}).json()
    assert sem_manifesto["situacao"] == "com_pendencias"
    assert "PACOTE_SEM_MANIFESTO" in [p["codigo"] for p in sem_manifesto["relatorio"]["pendencias"]]
    vazia = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "caminho": "nao-existe"}).json()
    assert vazia["situacao"] == "com_pendencias"
    assert [p["codigo"] for p in vazia["relatorio"]["pendencias"] if p["gravidade"] == "erro"] == ["PACOTE_VAZIO"]


def test_rascunho_recusa_pasta_invalida_e_usa_o_commit_fixado(cliente, github, sessao, administrador,
                                                              tmp_path) -> None:
    conexao = _conectar(cliente)
    corpo = _origem(conexao)
    antes = _rascunhos_no_banco(sessao)
    for caminho in ("../robo", "/robo", "\\robo", "robo/", "robo//a", "robo/../a", "a\\b", "a:b", "con", "x" * 301, 7):
        r = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "caminho": caminho})
        assert r.status_code == 422, (caminho, r.text)
        assert r.json()["error"]["message"] == "Pasta da automação inválida.", caminho
    assert _rascunhos_no_banco(sessao) == antes

    # O commit da lista de automações: usado no lugar de resolver o ramo (as escolhidas saem do mesmo commit).
    outro = "b" * 40
    chave = f"robo.fixado.{_categoria(sessao)}"
    github.outros_tarballs[outro] = _tarball(_projeto(tmp_path / "robo", chave))
    github.chamadas.clear()
    r = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "caminho": "", "commit": outro.upper()})
    assert r.status_code == 201, r.text
    assert (r.json()["commit"], r.json()["referencia"], r.json()["tipo_de_referencia"], r.json()["chave"],
            r.json()["caminho"]) == (outro, "main", "ramo", chave, "")
    assert "GET /repos/biason/robo/commits/main" not in github.chamadas
    assert f"GET /repos/biason/robo/tarball/{outro}" in github.chamadas
    invalido = cliente.post(f"{RASCUNHOS}/github", json={**corpo, "commit": "abc"})
    assert invalido.status_code == 422 and "Commit inválido" in invalido.json()["error"]["message"]


def test_publicar_de_novo_traz_de_volta_a_automacao_apagada(cliente, github, sessao, administrador, tmp_path) -> None:
    from modules.catalog.application.use_cases import PublishAutomationVersion
    from modules.catalog.domain.errors import CatalogValidationError
    from modules.catalog.infrastructure.adapters import build_catalog_adapters

    _runtime_python(sessao)
    categoria = _categoria(sessao)
    chave = f"robo.apagado.{categoria}"
    raiz = _projeto(tmp_path / "robo", chave)
    github.tarball = _tarball(raiz)
    conexao = _conectar(cliente)
    corpo = _origem(conexao)
    primeira = cliente.post(f"{RASCUNHOS}/github", json=corpo).json()
    publicada = cliente.post(f"{RASCUNHOS}/{primeira['id']}/publicar", json={"category_id": categoria}).json()
    automation_id, versao = publicada["automation_id"], publicada["automation_version_id"]
    assert cliente.delete(f"/api/v1/automations/{automation_id}").status_code == 204

    def conferir(versao_id: int) -> None:
        sessao.expire_all()
        partes = build_catalog_adapters(sessao)
        PublishAutomationVersion(partes.catalog, partes.audit, partes.outbox, partes.transaction).conferir(
            automation_id, versao_id)

    with pytest.raises(CatalogValidationError, match="Archived"):  # pelos outros caminhos, apagada não publica
        conferir(versao)
    github.arvore = {"automation.yaml": (raiz / "automation.yaml").read_bytes()}
    achada = cliente.post(AUTOMACOES, json=corpo).json()["automacoes"][0]
    assert achada["automacao_existente"] == {"id": automation_id, "nome": "Robô de teste", "arquivada": True}

    # O mesmo commit: a versão já existe com o mesmo conteúdo; publicar só aponta para ela e traz a automação de volta.
    de_novo = cliente.post(f"{RASCUNHOS}/github", json=corpo).json()
    relatorio = de_novo["relatorio"]
    assert de_novo["situacao"] == "pronto", relatorio["pendencias"]
    assert relatorio["automacao_existente"] == {"id": automation_id, "nome": "Robô de teste", "arquivada": True}
    apagada = next(p for p in relatorio["pendencias"] if p["codigo"] == "AUTOMACAO_APAGADA")
    assert apagada["gravidade"] == "aviso" and apagada["mensagem"] == "a automação «Robô de teste» foi apagada do catálogo"
    assert apagada["impacto"] == "publicar traz a automação de volta com esta versão (o histórico continua)"
    assert cliente.post(f"{RASCUNHOS}/{de_novo['id']}/publicar", json={}).json() == {
        "automation_version_id": versao, "automation_id": automation_id, "ja_existia": True}
    conferir(versao)  # a versão que já existia pode ser assinada de novo

    # Apagada outra vez e uma versão nova: entra e a automação volta, na mesma transação.
    assert cliente.delete(f"/api/v1/automations/{automation_id}").status_code == 204
    github.tarball = _tarball(_projeto(tmp_path / "robo2", chave, versao="1.0.1"))
    nova = cliente.post(f"{RASCUNHOS}/github", json=corpo).json()
    assert nova["situacao"] == "pronto", nova["relatorio"]["pendencias"]
    assert "AUTOMACAO_APAGADA" in [p["codigo"] for p in nova["relatorio"]["pendencias"]]
    publicada = cliente.post(f"{RASCUNHOS}/{nova['id']}/publicar", json={})
    assert publicada.status_code == 200, publicada.text
    assert publicada.json()["automation_id"] == automation_id
    conferir(publicada.json()["automation_version_id"])
    estado = sessao.execute(text("SELECT status, is_active FROM automations WHERE id = :a"), {"a": automation_id}).one()
    assert tuple(estado) == ("active", True)
    voltas = sessao.execute(text("SELECT actor_id, before, after FROM audit_events WHERE action = 'automation.restored'"
                                 " AND resource_id = :a ORDER BY occurred_at"), {"a": str(automation_id)}).all()
    assert [(v.actor_id, v.before, v.after) for v in voltas] == [("1", {"status": "archived"}, {"status": "active"})] * 2


# -- pasta local --------------------------------------------------------------------------------------------------------
def _lista_do_navegador(raiz: Path) -> tuple[list[dict], dict[str, str]]:
    """O que o navegador manda: arquivos um a um, o ambiente somado numa linha e o texto das regras."""
    arquivos, textos = [], {}
    for caminho in sorted(raiz.rglob("*")):
        relativo = caminho.relative_to(raiz).as_posix()
        if not caminho.is_file() or relativo.startswith(".venv/"):
            continue
        arquivos.append({"caminho": relativo, "tamanho": caminho.stat().st_size})
        if caminho.name in (".gitignore", ".deployignore") or relativo in ("automation.yaml", ".python-version",
                                                                          "requirements.txt"):
            textos[relativo] = caminho.read_text(encoding="utf-8")
    venv = [p for p in (raiz / ".venv").rglob("*") if p.is_file()]
    arquivos.append({"caminho": ".venv/pyvenv.cfg", "tamanho": sum(p.stat().st_size for p in venv), "quantos": len(venv)})
    return arquivos, textos


def _zip_sem_compressao(raiz: Path, caminhos: list[str], trocar: dict[str, bytes] | None = None) -> bytes:
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", compression=zipfile.ZIP_STORED) as zf:
        for caminho in caminhos:
            zf.writestr(zipfile.ZipInfo(caminho, (1980, 1, 1, 0, 0, 0)),
                        (trocar or {}).get(caminho, (raiz / caminho).read_bytes()))
    return memoria.getvalue()


def test_publica_a_pasta_local_enviada_em_partes_e_retoma(cliente, sessao, administrador, tmp_path) -> None:
    categoria = _categoria(sessao)
    chave = f"robo.pasta.{categoria}"
    raiz = _projeto(tmp_path / "robo-pasta", chave)
    arquivos, textos = _lista_do_navegador(raiz)

    r = cliente.post(f"{RASCUNHOS}/pasta", json={"pasta": "robo-pasta", "arquivos": arquivos, "textos": textos})
    assert r.status_code == 201, r.text
    rascunho = r.json()
    assert rascunho["situacao"] == "aguardando_envio", rascunho["relatorio"]["pendencias"]
    assert rascunho["caminho"] is None  # só o GitHub tem a pasta no repositório
    relatorio = rascunho["relatorio"]
    venv = next(e for e in relatorio["excluidos"]["lista"] if e["caminho"] == ".venv/")
    assert venv["arquivos"] == 2 and venv["origem"] == "sempre_fora"
    aprovados = [a["caminho"] for a in relatorio["incluidos"]["lista"]]
    assert ".env" not in aprovados and not any(c.startswith("tests/") for c in aprovados)
    inteira = cliente.get(f"{RASCUNHOS}/{rascunho['id']}/arquivos").json()["arquivos"]  # o relatório corta em 2.000
    assert inteira == [{"caminho": a["caminho"], "tamanho": a["tamanho"]} for a in relatorio["incluidos"]["lista"]]

    # Um arquivo a mais no ZIP: recusado.
    pacote = _zip_sem_compressao(raiz, [*aprovados, ".env"])
    envio = f"{RASCUNHOS}/{rascunho['id']}/envio"
    assert cliente.post(envio, json={"tamanho": len(pacote), "sha256": hashlib.sha256(pacote).hexdigest()}).status_code == 200
    assert cliente.put(f"{envio}?inicio=0", content=pacote).status_code == 200
    recusado = cliente.post(f"{envio}/concluir")
    assert recusado.status_code == 422 and ".env" in recusado.json()["error"]["message"]

    # O pacote certo, em duas partes, com uma parte fora de ordem no meio.
    pacote = _zip_sem_compressao(raiz, aprovados)
    meio = len(pacote) // 2
    iniciado = cliente.post(envio, json={"tamanho": len(pacote), "sha256": hashlib.sha256(pacote).hexdigest()})
    assert iniciado.json()["envio"]["recebido"] == 0
    assert cliente.put(f"{envio}?inicio=0", content=pacote[:meio]).json()["recebido"] == meio
    fora = cliente.put(f"{envio}?inicio=0", content=pacote[:meio])
    assert fora.status_code == 409 and fora.json()["recebido"] == meio
    # Recomeçar com o mesmo pacote (a página recarregou): continua de onde parou.
    assert cliente.post(envio, json={"tamanho": len(pacote), "sha256": hashlib.sha256(pacote).hexdigest()}).json()[
        "envio"]["recebido"] == meio
    assert cliente.put(f"{envio}?inicio={meio}", content=pacote[meio:]).json()["recebido"] == len(pacote)
    pronto = cliente.post(f"{envio}/concluir")
    assert pronto.status_code == 200, pronto.text
    assert pronto.json()["situacao"] == "pronto", pronto.json()["relatorio"]["pendencias"]
    assert any(e["caminho"] == ".venv/" for e in pronto.json()["relatorio"]["excluidos"]["lista"])
    # Fase 4: a descrição em JSON é gerada pelo Portal depois do envio (o navegador não a manda).
    assert ".portal/automacao.json" in {a["caminho"] for a in pronto.json()["relatorio"]["incluidos"]["lista"]}

    sem_categoria = cliente.post(f"{RASCUNHOS}/{rascunho['id']}/publicar", json={})
    assert sem_categoria.status_code == 422 and "categoria" in sem_categoria.json()["error"]["message"]
    publicada = cliente.post(f"{RASCUNHOS}/{rascunho['id']}/publicar", json={"category_id": categoria})
    assert publicada.status_code == 200, publicada.text
    sessao.expire_all()
    origem = sessao.execute(text("SELECT p.manifesto_de_publicacao FROM automation_packages p"
                                 " WHERE p.automation_version_id = :v"),
                            {"v": publicada.json()["automation_version_id"]}).scalar_one()["origem"]
    assert origem == {"tipo": "pasta", "pasta": "robo-pasta", "publicado_por": "admin@portal.local"}
    assert cliente.post(f"{RASCUNHOS}/{rascunho['id']}/publicar", json={}).status_code == 409


def test_arquivo_que_muda_depois_do_relatorio_e_recusado(cliente, administrador, tmp_path) -> None:
    raiz = _projeto(tmp_path / "robo-muda", "robo.muda")
    arquivos, textos = _lista_do_navegador(raiz)
    rascunho = cliente.post(f"{RASCUNHOS}/pasta", json={"pasta": "x", "arquivos": arquivos, "textos": textos}).json()
    aprovados = [a["caminho"] for a in rascunho["relatorio"]["incluidos"]["lista"]]
    pacote = _zip_sem_compressao(raiz, aprovados, {"automation.yaml": b"mudou"})
    envio = f"{RASCUNHOS}/{rascunho['id']}/envio"
    cliente.post(envio, json={"tamanho": len(pacote), "sha256": hashlib.sha256(pacote).hexdigest()})
    cliente.put(f"{envio}?inicio=0", content=pacote)
    r = cliente.post(f"{envio}/concluir")
    assert r.status_code == 422 and "mudou de tamanho" in r.json()["error"]["message"]


def test_lista_com_segredo_conhecido_ou_extensao_recusada_nao_segue(cliente, administrador, tmp_path) -> None:
    raiz = _projeto(tmp_path / "robo-ext", "robo.ext")
    (raiz / "ajuda.ps1").write_text("Write-Output 1\n", encoding="utf-8")
    arquivos, textos = _lista_do_navegador(raiz)
    r = cliente.post(f"{RASCUNHOS}/pasta", json={"pasta": "x", "arquivos": arquivos, "textos": textos})
    assert r.json()["situacao"] == "com_pendencias"
    assert [p["codigo"] for p in r.json()["relatorio"]["pendencias"] if p["gravidade"] == "erro"] == ["EXTENSAO_RECUSADA"]
    assert cliente.post(f"{RASCUNHOS}/{r.json()['id']}/envio", json={"tamanho": 10, "sha256": "a" * 64}).status_code == 409


def test_limpeza_apaga_rascunhos_antigos_e_a_pasta_dos_vencidos(cliente, sessao, administrador, tmp_path) -> None:
    from modules.catalog.infrastructure.rascunhos import Rascunhos

    raiz = _projeto(tmp_path / "robo-limpo", "robo.limpo")
    arquivos, textos = _lista_do_navegador(raiz)
    rascunho = cliente.post(f"{RASCUNHOS}/pasta", json={"pasta": "x", "arquivos": arquivos, "textos": textos}).json()
    pacote = _zip_sem_compressao(raiz, [a["caminho"] for a in rascunho["relatorio"]["incluidos"]["lista"]])
    envio = f"{RASCUNHOS}/{rascunho['id']}/envio"
    cliente.post(envio, json={"tamanho": len(pacote), "sha256": hashlib.sha256(pacote).hexdigest()})
    cliente.put(f"{envio}?inicio=0", content=pacote[:10])
    pasta = Path(get_settings().publicacao_rascunhos_path) / rascunho["id"]
    assert pasta.exists()

    depois = datetime.now(UTC) + timedelta(days=2)
    sessao.expire_all()
    Rascunhos(sessao, agora=lambda: depois).limpar(datetime.now(UTC) - timedelta(days=1), 100)
    sessao.commit()
    assert not pasta.exists()
    assert cliente.get(f"{RASCUNHOS}/{rascunho['id']}").json()["situacao"] == "descartado"
    Rascunhos(sessao).limpar(depois, 100)
    sessao.commit()
    assert cliente.get(f"{RASCUNHOS}/{rascunho['id']}").status_code == 404


def _runtime_python(sessao) -> None:
    """O runtime python 3.12 publicado em Runtimes (o que o projeto gerado pede)."""
    sessao.execute(text("INSERT INTO runtimes (id, key, name, status) VALUES ('rtm-python-teste', 'python', 'Python',"
                        " 'published') ON CONFLICT DO NOTHING"))
    rid = sessao.execute(text("SELECT id FROM runtimes WHERE key = 'python'")).scalar_one()
    sessao.execute(text("INSERT INTO runtime_versions (id, runtime_id, version, operating_system, architecture, status,"
                        " published_at) SELECT 'rtv-python-312-teste', CAST(:r AS varchar), '3.12', 'windows', 'x64', 'published', now()"
                        " WHERE NOT EXISTS (SELECT 1 FROM runtime_versions WHERE runtime_id = CAST(:r AS varchar) AND version = '3.12'"
                        " AND status = 'published')"), {"r": rid})
    sessao.commit()


# -- assinar pela janela do Portal Biason ---------------------------------------------------------------------------------
def test_janela_lista_mostra_e_assina_a_versao_publicada(cliente, github, sessao, administrador, tmp_path) -> None:
    """O Portal deixa a versão esperando assinatura; a janela deste PC lista, pede o manifesto, assina com a chave de
    conteúdo (como o C# faz: ES256 sobre o JCS) e devolve. O Portal confere a cadeia e o pacote e publica."""
    from modules.shared.infrastructure import confianca
    from tests.db.confianca_de_teste import CONTEUDO, garantir_declaracao, key_id
    from tests.db.semente import agente, maquina

    garantir_declaracao(sessao)
    ag = agente(sessao, maquina(sessao))
    _runtime_python(sessao)
    categoria = _categoria(sessao)
    chave = f"robo.janela.{categoria}"
    github.tarball = _tarball(_projeto(tmp_path / "robo", chave))
    conexao = _conectar(cliente)
    rascunho = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason",
                                                          "repositorio": "robo", "referencia": "v1.0.0",
                                                          "tipo": "tag"}).json()
    versao = cliente.post(f"{RASCUNHOS}/{rascunho['id']}/publicar", json={"category_id": categoria}).json()[
        "automation_version_id"]

    lista = cliente.get(f"/api/v1/janela/{ag.agent_id}/versoes-para-assinar").json()
    assert lista["pronta"] is True
    item = next(v for v in lista["versoes"] if v["versao_id"] == versao)
    assert (item["commit"], item["tag"], item["versao"]) == (COMMIT, "v1.0.0", "1.0.0")

    pedido = cliente.post(f"/api/v1/janela/{ag.agent_id}/versoes/{versao}/assinatura/pedido")
    assert pedido.status_code == 201, pedido.text
    previa = pedido.json()
    assert "documento" not in previa and previa["commit"] == COMMIT
    assert key_id(CONTEUDO) in previa["chaves_declaradas"]
    assert {a["caminho"] for a in previa["manifesto"]["arquivos"]} == {
        a["caminho"] for a in rascunho["relatorio"]["incluidos"]["lista"]}

    manifesto = previa["manifesto"]
    envelope = confianca.montar_envelope(manifesto, [{"key_id": key_id(CONTEUDO),
                                                      "assinatura": confianca.assinar(CONTEUDO, manifesto)}])
    assinada = cliente.post(f"/api/v1/janela/{ag.agent_id}/versoes/{versao}/assinatura", json={"envelope": envelope})
    assert assinada.status_code == 201, assinada.text
    assert assinada.json()["situacao"] == "assinada"
    depois = cliente.get(f"/api/v1/janela/{ag.agent_id}/versoes-para-assinar").json()["versoes"]
    assert all(v["versao_id"] != versao for v in depois)
    # Outra vez o mesmo envelope: o pedido já foi usado.
    assert cliente.post(f"/api/v1/janela/{ag.agent_id}/versoes/{versao}/assinatura",
                        json={"envelope": envelope}).status_code == 422

    # Assinada, a versão não muda mais: o mesmo número com outro conteúdo é erro, com o próximo número sugerido.
    github.tarball = _tarball(_projeto(tmp_path / "robo-outro", chave, extra="X = 2\n"))
    outra = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason",
                                                       "repositorio": "robo", "referencia": "main", "tipo": "ramo"}).json()
    erro = outra["relatorio"]["pendencias"][0]
    assert outra["situacao"] == "com_pendencias" and erro["codigo"] == "VERSAO_JA_PUBLICADA"
    assert "já foi assinada" in erro["mensagem"] and erro["sugestao"].endswith("para 1.0.1")


# -- instalar a chave que assina, pela tela (15/12/2026) --------------------------------------------------------------
def test_instalar_a_chave_do_portal_pela_tela_confere_senha_e_declaracao(cliente, sessao, administrador) -> None:
    """Sem PUBLICACAO_PASTA_DA_CHAVE, o Portal usa ``<pasta de dados>/chave-do-portal``; a tela instala ali a chave de
    conteúdo cifrada. Senha errada e chave fora da declaração são recusadas; a senha nunca volta nem fica gravada."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    from modules.catalog.infrastructure.publicacao import montar_publicacao
    from tests.db.confianca_de_teste import CONTEUDO, garantir_declaracao, key_id

    garantir_declaracao(sessao)
    pasta = get_settings().pasta_da_chave_do_portal
    shutil.rmtree(pasta, ignore_errors=True)
    assert montar_publicacao(sessao)._impedimento_no_portal() == "sem_configuracao"

    def cifrada(chave: ec.EllipticCurvePrivateKey, senha: bytes) -> str:
        return chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.BestAvailableEncryption(senha)).decode("ascii")

    rota = "/api/v1/publicacao/chave-do-portal"
    errada = cliente.post(rota, json={"chave": cifrada(CONTEUDO, b"senha-certa-123"), "senha": "outra-senha"})
    assert errada.status_code == 422 and errada.json()["codigo"] == "SENHA_RECUSADA"
    fora = cliente.post(rota, json={"chave": cifrada(ec.generate_private_key(ec.SECP256R1()), b"senha-certa-123"),
                                    "senha": "senha-certa-123"})
    assert fora.status_code == 422 and "não está na declaração vigente" in fora.json()["erro"]
    aberta = CONTEUDO.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()).decode("ascii")
    assert cliente.post(rota, json={"chave": aberta, "senha": "x"}).status_code == 422  # só chave com senha
    assert not (pasta / "chave-conteudo-privada.pem").exists()

    instalada = cliente.post(rota, json={"chave": cifrada(CONTEUDO, b"senha-certa-123"), "senha": "senha-certa-123"})
    assert instalada.status_code == 201, instalada.text
    assert instalada.json() == {"key_id": key_id(CONTEUDO), "assinar_no_portal": True}
    assert "senha-certa-123" not in instalada.text
    assert b"ENCRYPTED PRIVATE KEY" in (pasta / "chave-conteudo-privada.pem").read_bytes()
    sessao.expire_all()
    assert montar_publicacao(sessao).pronta_no_portal() is True
    auditoria = sessao.execute(text("SELECT metadata FROM audit_events WHERE action = 'publicacao.chave_instalada'"
                                    " ORDER BY occurred_at DESC LIMIT 1")).scalar_one()
    assert auditoria == {"key_id": key_id(CONTEUDO)}  # nada da senha
    shutil.rmtree(pasta, ignore_errors=True)


def test_declaracao_deixada_na_pasta_local_e_recebida_sem_pedir(cliente, sessao, administrador, monkeypatch) -> None:
    """15/12/2026: sem declaração de chaves válida, o Portal acha ``declaracao*.json`` na pasta da chave (ou em local/)
    e recebe sozinho quando a tela consulta a assinatura, conferindo a cadeia igual ao envio pela tela."""
    from tests.db.confianca_de_teste import declaracao, maior_sequencia, texto
    from tests.db.semente import automacao as semente_automacao

    monkeypatch.setenv("PUBLICACAO_PROCURAR_DECLARACAO_LOCAL", "true")
    get_settings.cache_clear()
    sequencia = maior_sequencia(sessao) + 1
    sessao.execute(text("DELETE FROM catalogo_declaracoes_de_chaves"))
    sessao.commit()
    pasta = get_settings().pasta_da_chave_do_portal
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "declaracao-de-chaves-teste.json").write_bytes(texto(declaracao(sequencia)))
    try:
        automation_id = semente_automacao(sessao)[0]
        estado = cliente.get(f"/api/v1/publicacao/automacoes/{automation_id}")
        assert estado.status_code == 200, estado.text
        assert estado.json()["declaracao_valida"] is True
        sessao.expire_all()
        assert sessao.execute(text("SELECT max(sequencia) FROM catalogo_declaracoes_de_chaves")).scalar_one() == sequencia
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
        get_settings.cache_clear()
