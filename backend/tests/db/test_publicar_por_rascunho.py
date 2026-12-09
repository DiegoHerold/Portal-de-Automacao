"""Publicar automação (Fase 2, 09/12/2026): GitHub por token fine-grained e pasta local, pelo mesmo empacotador.

O GitHub é simulado por ``httpx.MockTransport``: nenhum teste fala com o GitHub de verdade. O projeto usado é o que o
``portal-automacoes nova`` gera, com lixo de verdade em volta (ambiente, .env, testes).
"""

from __future__ import annotations

import hashlib
import io
import tarfile
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from infrastructure.config import get_settings
from infrastructure.github import client as github_client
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
        self.chamadas: list[str] = []
        self.conta = "biason-ti"

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.chamadas.append(f"{pedido.method} {pedido.url.path}")
        if pedido.headers.get("Authorization") not in (f"Bearer {TOKEN}", f"Bearer {OUTRO_TOKEN}"):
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
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def github(monkeypatch):
    simulado = GithubSimulado()
    monkeypatch.setattr(github_client, "TRANSPORTE", httpx.MockTransport(simulado))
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
    assert {a["caminho"] for a in linha.manifesto_de_publicacao["arquivos"]} == set(incluidos)
    from infrastructure.storage import get_package_storage

    guardado = get_package_storage().open_local_path(get_settings().packages_bucket_name, linha.object_key).read_bytes()
    assert hashlib.sha256(guardado).hexdigest() == linha.sha256
    assert not (Path(get_settings().publicacao_rascunhos_path) / rascunho["id"]).exists()  # a pasta some ao publicar

    # O mesmo commit de novo: o mesmo conteúdo, nada a publicar (e nenhuma versão nova).
    de_novo = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason",
                                                         "repositorio": "robo", "referencia": "v1.0.0", "tipo": "tag"})
    assert de_novo.json()["relatorio"]["versao_existente"] == {"id": versao, "mesmo_conteudo": True}
    repetida = cliente.post(f"{RASCUNHOS}/{de_novo.json()['id']}/publicar", json={})
    assert repetida.json() == {"automation_version_id": versao, "ja_existia": True}

    # Mesma versão, outro conteúdo: uma versão publicada não muda.
    github.tarball = _tarball(_projeto(tmp_path / "robo2", chave, extra="X = 2\n"))
    mudou = cliente.post(f"{RASCUNHOS}/github", json={"conexao_id": conexao["id"], "dono": "biason",
                                                       "repositorio": "robo", "referencia": "main", "tipo": "ramo"})
    assert mudou.json()["situacao"] == "com_pendencias"
    assert mudou.json()["relatorio"]["pendencias"][0]["codigo"] == "VERSAO_JA_PUBLICADA"
    assert cliente.post(f"{RASCUNHOS}/{mudou.json()['id']}/publicar", json={}).status_code == 409
    assert sessao.execute(text("SELECT count(*) FROM automation_versions v JOIN automations a ON a.id = v.automation_id"
                               " WHERE a.key = :k"), {"k": chave}).scalar_one() == 1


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
