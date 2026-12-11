"""Empacotador único: o que entra, o que fica fora e por quê, e o pacote determinístico."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from portal_automacoes import pacote
from portal_automacoes.modelo import criar
from portal_automacoes.pacote import (
    INCLUIR,
    PADRAO,
    SEGURANCA,
    SEMPRE_FORA,
    Arquivo,
    PacoteInvalido,
    compilar,
    decidir,
    montar,
    planejar,
)

MANIFESTO = """schema_version: '1.2'
automation: {id: exemplo, name: Exemplo, version: 1.0.0}
entrypoint: {type: python-module, module: exemplo.principal}
"""


def _casa(padrao: str, caminho: str, pasta: bool = False) -> bool:
    regra = compilar(padrao, origem="t", onde="t")
    assert regra is not None
    return regra.casa(caminho, pasta) and not regra.negada


@pytest.mark.parametrize(("padrao", "caminho", "pasta", "esperado"), [
    ("*.log", "a.log", False, True),
    ("*.log", "x/y/a.log", False, True),
    ("/build", "build", True, True),
    ("/build", "x/build", True, False),
    ("docs/*.md", "docs/a.md", False, True),
    ("docs/*.md", "docs/sub/a.md", False, False),
    ("docs/*.md", "x/docs/a.md", False, False),
    ("**/cache", "a/b/cache", True, True),
    ("**/cache", "cache", True, True),
    ("a/**", "a/x/y.txt", False, True),
    ("a/**/b", "a/b", True, True),
    ("a/**/b", "a/x/y/b", True, True),
    ("cache/", "cache", False, False),  # só pasta
    ("cache/", "cache", True, True),
    ("[ab].txt", "a.txt", False, True),
    ("[!ab].txt", "a.txt", False, False),
    ("[!ab].txt", "c.txt", False, True),
    ("\\#nota", "#nota", False, True),
    ("?.py", "a.py", False, True),
    ("?.py", "ab.py", False, False),
])
def test_regras_seguem_o_gitignore(padrao: str, caminho: str, pasta: bool, esperado: bool) -> None:
    assert _casa(padrao, caminho, pasta) is esperado


def test_linhas_vazias_e_comentarios_nao_viram_regra() -> None:
    assert compilar("", origem="t", onde="t") is None
    assert compilar("# comentário", origem="t", onde="t") is None
    assert compilar("   ", origem="t", onde="t") is None


def _plano(arquivos: dict[str, int], textos: dict[str, str] | None = None) -> pacote.Plano:
    textos = {"automation.yaml": MANIFESTO, ".python-version": "3.12.10\n", **(textos or {})}
    lista = [Arquivo(c, t) for c, t in {"automation.yaml": len(MANIFESTO), ".python-version": 8, "exemplo/principal.py": 10,
                                         **arquivos}.items()]
    return decidir(lista, textos)


def _excluido(plano: pacote.Plano, caminho: str) -> pacote.Exclusao:
    for e in plano.excluidos:
        if e.caminho == caminho:
            return e
    raise AssertionError(f"{caminho} não está entre os excluídos: {[e.caminho for e in plano.excluidos]}")


def test_seguranca_vence_o_incluir_e_o_modelo_de_env_entra() -> None:
    manifesto = MANIFESTO + "publicacao:\n  incluir: ['.env', 'chaves/*.pem']\n"
    plano = _plano({".env": 50, ".env.example": 20, "chaves/certificado.pem": 900, "config/id_rsa": 10},
                   {"automation.yaml": manifesto})
    assert ".env" not in plano.caminhos() and ".env.example" in plano.caminhos()
    for caminho in (".env", "chaves/certificado.pem", "config/id_rsa"):
        assert _excluido(plano, caminho).origem == SEGURANCA
    assert {e.caminho for e in plano.sensiveis} == {".env", "chaves/certificado.pem", "config/id_rsa"}
    assert {p.codigo for p in plano.pendencias} == {"ARQUIVO_SENSIVEL"}
    assert plano.ok  # sensível sai sozinho: não impede publicar


def test_historico_do_git_sai_inteiro_por_seguranca() -> None:
    plano = _plano({".git/config": 100, ".git/objects/ab/cd": 5000})
    git = _excluido(plano, ".git/")
    assert (git.origem, git.arquivos, git.tamanho) == (SEGURANCA, 2, 5100)


def test_ambiente_python_sai_mesmo_com_outro_nome_e_mesmo_com_incluir() -> None:
    manifesto = MANIFESTO + "publicacao:\n  incluir: ['ambiente/**', '.venv/**']\n"
    plano = _plano({"ambiente/pyvenv.cfg": 1, "ambiente/Lib/x.py": 7, ".venv/Lib/y.py": 3, "node_modules/a/b.js": 2},
                   {"automation.yaml": manifesto})
    assert plano.caminhos() == [".python-version", "automation.yaml", "exemplo/principal.py"]
    assert _excluido(plano, "ambiente/").origem == SEMPRE_FORA
    assert _excluido(plano, "ambiente/").arquivos == 2
    assert _excluido(plano, ".venv/").origem == SEMPRE_FORA
    assert _excluido(plano, "node_modules/").origem == SEMPRE_FORA


def test_incluir_traz_de_volta_o_que_o_gitignore_e_os_padroes_tiram() -> None:
    manifesto = MANIFESTO + "publicacao:\n  incluir: ['modelos/*.xlsx', 'dados/tabela.db']\n"
    plano = _plano({"modelos/planilha.xlsx": 40, "modelos/rascunho.xlsx": 40, "dados/tabela.db": 30, "dados/outra.db": 30},
                   {"automation.yaml": manifesto, ".gitignore": "modelos/\n"})
    assert "modelos/planilha.xlsx" in plano.caminhos() and "dados/tabela.db" in plano.caminhos()
    assert plano.trazidos_de_volta["dados/tabela.db"] == "dados/tabela.db"
    assert _excluido(plano, "dados/").arquivos == 1  # só a outra
    assert _excluido(plano, "dados/").origem == PADRAO
    assert all(e.origem != INCLUIR for e in plano.excluidos)


def test_ultima_linha_vence_e_deployignore_vem_depois_do_gitignore() -> None:
    plano = _plano({"a.log": 1, "importante.log": 2, "notas.txt": 3, "docs/manual.md": 4, "docs/rascunho.md": 5},
                   {".gitignore": "*.txt\n", ".deployignore": "!notas.txt\ndocs/rascunho.md\n",
                    "automation.yaml": MANIFESTO + "publicacao:\n  excluir: ['docs/manual.md']\n"})
    assert "notas.txt" in plano.caminhos()  # o .deployignore trouxe de volta
    assert _excluido(plano, "a.log").origem == PADRAO
    assert _excluido(plano, "docs/rascunho.md").onde == ".deployignore:2"
    assert _excluido(plano, "docs/manual.md").origem == "publicacao.excluir"


def test_pasta_fora_leva_tudo_mesmo_com_exclamacao_como_no_git() -> None:
    plano = _plano({"saidas/a.csv": 1, "saidas/manter.csv": 2}, {".gitignore": "saidas/\n!saidas/manter.csv\n"})
    assert _excluido(plano, "saidas/").arquivos == 2


def test_gitignore_de_subpasta_vale_so_dentro_dela() -> None:
    plano = _plano({"exemplo/temp.csv": 1, "outra/temp.csv": 2}, {"exemplo/.gitignore": "*.csv\n"})
    assert "outra/temp.csv" in plano.caminhos()
    assert _excluido(plano, "exemplo/temp.csv").onde == "exemplo/.gitignore:1"


@pytest.mark.parametrize("caminho", ["CON.txt", "a/../b.py", "pasta./x.py", "dir/aux", "x/a:b.py", "/abs.py", "C:/x.py"])
def test_caminho_que_nao_serve_no_windows_impede(caminho: str) -> None:
    plano = _plano({caminho: 1})
    assert [p.codigo for p in plano.pendencias] == ["CAMINHO_INVALIDO"]
    assert not plano.ok


def test_dois_nomes_que_so_mudam_maiusculas_impedem() -> None:
    plano = _plano({"exemplo/Util.py": 1, "exemplo/util.py": 1})
    assert [p.codigo for p in plano.pendencias] == ["CAMINHO_REPETIDO"]


def test_codigo_e_dependencias_fora_do_pacote_impedem() -> None:
    manifesto = MANIFESTO.replace("exemplo.principal", "tests.entrada") + (
        "testes:\n  prontidao:\n    - {chave: x, nome: X, funcao: 'scripts.prontidao:x'}\n")
    plano = decidir([Arquivo("automation.yaml", 1), Arquivo("tests/entrada.py", 1), Arquivo("scripts/prontidao.py", 1),
                     Arquivo("requirements.txt", 1)],
                    {"automation.yaml": manifesto, ".deployignore": "scripts/\nrequirements.txt\n"})
    codigos = [p.codigo for p in plano.pendencias]
    assert codigos.count("CODIGO_FORA_DO_PACOTE") == 2
    assert "DEPENDENCIAS_FORA_DO_PACOTE" in codigos
    mensagem = next(p.mensagem for p in plano.pendencias if "entrypoint" in p.mensagem)
    assert "testes do desenvolvimento" in mensagem


def test_sem_manifesto_e_vazio_impedem() -> None:
    assert [p.codigo for p in decidir([Arquivo("a.py", 1)], {}).pendencias] == ["PACOTE_SEM_MANIFESTO"]
    assert [p.codigo for p in decidir([Arquivo(".env", 1)], {}).pendencias] == ["PACOTE_VAZIO"]


def test_limites_de_tamanho() -> None:
    plano = decidir([Arquivo("automation.yaml", 1), Arquivo(".python-version", 8), Arquivo("grande.bin", 60 * 1024 * 1024)],
                    {"automation.yaml": MANIFESTO, ".python-version": "3.12.10"}, limite_do_pacote=10 * 1024 * 1024)
    assert {p.codigo: p.gravidade for p in plano.pendencias} == {"PACOTE_GRANDE": "erro", "ARQUIVO_GRANDE": "aviso"}
    plano = decidir([Arquivo("automation.yaml", 1), Arquivo(".python-version", 8), Arquivo("enorme.bin", 101 * 1024 * 1024)],
                    {"automation.yaml": MANIFESTO, ".python-version": "3.12.10"})
    assert {p.codigo: p.gravidade for p in plano.pendencias} == {"ARQUIVO_GRANDE_DEMAIS": "erro"}


def _projeto(raiz: Path) -> Path:
    criar(raiz, nome="Exemplo", python="3.12.10")
    (raiz / ".venv" / "Lib").mkdir(parents=True)
    (raiz / ".venv" / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
    (raiz / ".venv" / "Lib" / "grande.py").write_bytes(b"x" * 5000)
    (raiz / ".git").mkdir()
    (raiz / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (raiz / ".env").write_text("SENHA=123\n", encoding="utf-8")
    (raiz / "saida.log").write_text("log\n", encoding="utf-8")
    return raiz


def test_planejar_a_pasta_soma_ambiente_e_git_sem_abrir_um_por_um(tmp_path: Path) -> None:
    raiz = _projeto(tmp_path / "exemplo")
    plano = planejar(raiz)
    assert "automation.yaml" in plano.caminhos() and "exemplo/prontidao.py" in plano.caminhos()
    assert not any(c.startswith((".venv/", ".git/", "tests/")) for c in plano.caminhos())
    venv = _excluido(plano, ".venv/")
    assert venv.origem == SEMPRE_FORA and venv.arquivos == 2 and venv.tamanho > 5000
    assert _excluido(plano, ".git/").origem == SEGURANCA
    assert _excluido(plano, ".env").sensivel
    motivos = plano.motivos()
    assert motivos[0]["tamanho"] >= motivos[-1]["tamanho"]
    assert plano.ok, [p.mensagem for p in plano.pendencias]


def test_lista_do_navegador_da_o_mesmo_plano_que_a_pasta(tmp_path: Path) -> None:
    raiz = _projeto(tmp_path / "exemplo")
    da_pasta = planejar(raiz)
    arquivos = [Arquivo(p.relative_to(raiz).as_posix(), p.stat().st_size) for p in sorted(raiz.rglob("*")) if p.is_file()]
    textos = {a.caminho: (raiz / a.caminho).read_text(encoding="utf-8") for a in arquivos
              if a.caminho.endswith((".gitignore", ".deployignore")) or a.caminho == "automation.yaml"}
    da_lista = decidir(arquivos, textos)
    assert da_lista.caminhos() == da_pasta.caminhos()
    assert [(e.caminho, e.arquivos, e.origem) for e in da_lista.excluidos] == \
        [(e.caminho, e.arquivos, e.origem) for e in da_pasta.excluidos]


def _base(*extras: Arquivo) -> pacote.Plano:
    return decidir([Arquivo("automation.yaml", len(MANIFESTO)), Arquivo(".python-version", 8),
                    Arquivo("exemplo/principal.py", 10), *extras],
                   {"automation.yaml": MANIFESTO, ".python-version": "3.12.10\n"})


def test_navegador_manda_somadas_as_pastas_que_ficam_sempre_fora() -> None:
    plano = _base(Arquivo(".venv/…", 9000, quantos=120), Arquivo("ambiente/pyvenv.cfg", 7000, quantos=30),
                  Arquivo(".git/…", 3000, quantos=40), Arquivo("node_modules/…", 500, quantos=7))
    esperado = {".venv/": (SEMPRE_FORA, 120, 9000), "ambiente/": (SEMPRE_FORA, 30, 7000),
                ".git/": (SEGURANCA, 40, 3000), "node_modules/": (SEMPRE_FORA, 7, 500)}
    assert {e.caminho: (e.origem, e.arquivos, e.tamanho) for e in plano.excluidos} == esperado
    assert plano.caminhos() == [".python-version", "automation.yaml", "exemplo/principal.py"]
    assert plano.ok, [p.mensagem for p in plano.pendencias]


def test_soma_de_pasta_que_entra_impede() -> None:
    plano = decidir([Arquivo("automation.yaml", len(MANIFESTO)), Arquivo(".python-version", 8),
                     Arquivo("exemplo/principal.py", 10), Arquivo("exemplo/modelos/…", 400, quantos=12)],
                    {"automation.yaml": MANIFESTO, ".python-version": "3.12.10\n"})
    assert [p.codigo for p in plano.pendencias] == ["LISTA_INVALIDA"]
    assert "exemplo/modelos/…" not in plano.caminhos() and not plano.ok


def test_pacote_sai_igual_para_o_mesmo_conteudo_e_traz_os_hashes(tmp_path: Path) -> None:
    raiz = _projeto(tmp_path / "exemplo")
    plano = planejar(raiz)
    um = montar(plano, raiz, tmp_path / "um.zip")
    dois = montar(planejar(raiz), raiz, tmp_path / "dois.zip")
    assert um.sha256 == dois.sha256 and um.conteudo_sha256 == dois.conteudo_sha256
    with zipfile.ZipFile(um.caminho) as zf:
        nomes = zf.namelist()
        assert nomes == sorted(nomes) == plano.caminhos()
        assert {i.date_time for i in zf.infolist()} == {(1980, 1, 1, 0, 0, 0)}
        manifesto = zf.read("automation.yaml")
    registro = next(a for a in um.arquivos if a["caminho"] == "automation.yaml")
    assert registro["sha256"] == hashlib.sha256(manifesto).hexdigest()
    assert um.conteudo_sha256 == pacote.conteudo_sha256(reversed(um.arquivos))
    publicacao = um.manifesto_de_publicacao(plano, {"tipo": "pasta"})
    assert publicacao["pacote"]["sha256"] == um.sha256 and publicacao["automacao"]["id"] == "exemplo"
    assert publicacao["excluidos"]["arquivos"] == plano.arquivos_excluidos
    json.dumps(publicacao)  # serializável


def test_arquivo_que_muda_depois_do_relatorio_nao_entra(tmp_path: Path) -> None:
    raiz = _projeto(tmp_path / "exemplo")
    plano = planejar(raiz)
    (raiz / "automation.yaml").write_text((raiz / "automation.yaml").read_text(encoding="utf-8") + "# mudou\n",
                                          encoding="utf-8")
    with pytest.raises(PacoteInvalido, match="mudou durante o empacotamento"):
        montar(plano, raiz, tmp_path / "p.zip")


def test_plano_com_erro_nao_monta(tmp_path: Path) -> None:
    with pytest.raises(PacoteInvalido):
        montar(decidir([Arquivo("a.py", 1)], {}), tmp_path, tmp_path / "p.zip")


def test_segredo_em_formato_conhecido_impede_e_nao_repete_o_do_validador(tmp_path: Path) -> None:
    raiz = _projeto(tmp_path / "exemplo")
    token = "github_pat_" + "A1" * 30
    (raiz / "notas.txt").write_text(f"linha\nuse {token}\n", encoding="utf-8")
    plano = planejar(raiz)
    achados = pacote.procurar_segredos(plano, raiz)
    assert [(a.codigo, a.arquivo, a.linha) for a in achados] == [("SEGREDO_NO_PACOTE", "notas.txt", 2)]
    assert token not in achados[0].mensagem
    from portal_automacoes.conformidade.achado import ERRO, Achado

    plano.pendencias += achados
    do_validador = [Achado("SEGREDO_NO_CODIGO", ERRO, "segredo", "notas.txt", 2)]
    juntas = pacote.juntar_pendencias(plano, do_validador)
    assert [a.codigo for a in juntas if a.arquivo == "notas.txt"] == ["SEGREDO_NO_CODIGO"]


def test_comando_monta_o_pacote_e_sai_com_1_quando_algo_impede(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    raiz = _projeto(tmp_path / "exemplo")
    saida = tmp_path / "saida" / "pacote.zip"
    assert pacote.main(str(raiz), saida=str(saida), em_json=True, validar=False) == 0
    dados = json.loads(capsys.readouterr().out)
    assert dados["ok"] and saida.is_file() and dados["pacote"]["pacote"]["sha256"]
    assert all("impacto" in p for p in dados["pendencias"])
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    (vazio / "a.py").write_text("x = 1\n", encoding="utf-8")
    assert pacote.main(str(vazio), saida=str(tmp_path / "nao.zip"), validar=False) == 1
    assert "Não dá para publicar" in capsys.readouterr().out
    assert not (tmp_path / "nao.zip").exists()


SHA_A, SHA_B = "a" * 64, "b" * 64


def test_python_instalado_precisa_da_versao_exata_e_das_wheels_travadas() -> None:
    requisitos = (f"requests==2.32.3 \\\n    --hash=sha256:{SHA_A}\n"
                  f"portal-automacoes-sdk==0.11.0 --hash=sha256:{SHA_B}  # o SDK\n"
                  "# comentário\nlxml>=5\n")
    plano = decidir([Arquivo("automation.yaml", 1), Arquivo(".python-version", 5), Arquivo("exemplo/principal.py", 1),
                     Arquivo("requirements.txt", 1), Arquivo("wheels/requests-2.32.3-py3-none-any.whl", 9)],
                    {"automation.yaml": MANIFESTO, ".python-version": "3.12\n", "requirements.txt": requisitos})
    por_codigo = {p.codigo: p for p in plano.pendencias}
    assert set(por_codigo) == {"PYTHON_SEM_VERSAO_EXATA", "DEPENDENCIA_SEM_HASH", "DEPENDENCIAS_SEM_WHEELS"}
    assert por_codigo["DEPENDENCIA_SEM_HASH"].linha == 5
    assert "portal_automacoes_sdk==0.11.0" in por_codigo["DEPENDENCIAS_SEM_WHEELS"].mensagem
    assert "requests" not in por_codigo["DEPENDENCIAS_SEM_WHEELS"].mensagem


def test_modo_direto_nao_precisa_das_wheels() -> None:
    manifesto = MANIFESTO.replace("type: python-module, module: exemplo.principal", "type: externa")
    plano = decidir([Arquivo("automation.yaml", 1), Arquivo("requirements.txt", 1)],
                    {"automation.yaml": manifesto, "requirements.txt": "requests>=2\n"})
    assert plano.ok, [p.codigo for p in plano.pendencias]


def test_hash_da_wheel_confere_com_o_travado() -> None:
    requisitos = f"requests==2.32.3 --hash=sha256:{SHA_A}\n"
    arquivos = [{"caminho": "wheels/requests-2.32.3-py3-none-any.whl", "sha256": SHA_B, "tamanho": 1},
                {"caminho": "exemplo/principal.py", "sha256": SHA_B, "tamanho": 1}]
    assert [a.codigo for a in pacote.conferir_wheels(arquivos, requisitos)] == ["WHEEL_COM_HASH_DIFERENTE"]
    arquivos[0]["sha256"] = SHA_A
    assert pacote.conferir_wheels(arquivos, requisitos) == []



def test_descricao_da_automacao_entra_no_pacote_com_hash_e_troca_a_do_projeto(tmp_path: Path) -> None:
    """Fase 4: o Portal põe no pacote o automation.yaml interpretado em JSON (o Agent não lê YAML)."""
    import yaml

    raiz = _projeto(tmp_path / "exemplo")
    texto = (raiz / "automation.yaml").read_text(encoding="utf-8")
    texto = texto.replace("rotulo: Pasta de trabalho", "rotulo: Pasta de trabalho da máquina")
    texto += "validade: 2026-12-31\n"  # data sem aspas no YAML: vira texto ISO
    (raiz / "automation.yaml").write_text(texto, encoding="utf-8")
    manifesto = yaml.safe_load(texto)

    plano = planejar(raiz)
    abrir, avisos = pacote.com_descricao(plano, raiz, manifesto)
    assert avisos == [] and plano.caminhos().count(pacote.DESCRICAO_DA_AUTOMACAO) == 1
    um = montar(plano, abrir, tmp_path / "um.zip")
    gerado = pacote.descricao_da_automacao(manifesto)
    assert gerado == json.dumps(json.loads(gerado), sort_keys=True, ensure_ascii=False,
                                separators=(",", ":")).encode("utf-8")
    lido = json.loads(gerado)
    assert lido["configuracao"][0]["chave"] == "pasta_de_trabalho" and lido["schema_version"] == "1.3"
    assert lido["validade"] == "2026-12-31" and "máquina".encode() in gerado  # UTF-8, sem \u
    with zipfile.ZipFile(um.caminho) as zf:
        assert zf.read(pacote.DESCRICAO_DA_AUTOMACAO) == gerado
    registro = next(a for a in um.arquivos if a["caminho"] == pacote.DESCRICAO_DA_AUTOMACAO)
    assert registro == {"caminho": pacote.DESCRICAO_DA_AUTOMACAO, "tamanho": len(gerado),
                        "sha256": hashlib.sha256(gerado).hexdigest()}

    # O projeto trouxe um próprio: sai o dele, entra o gerado (com aviso); o mesmo yaml dá o mesmo pacote.
    (raiz / ".portal").mkdir()
    (raiz / ".portal" / "automacao.json").write_text('{"configuracao": []}', encoding="utf-8")
    plano = planejar(raiz)
    assert pacote.DESCRICAO_DA_AUTOMACAO in plano.caminhos()
    abrir, avisos = pacote.com_descricao(plano, raiz, manifesto)
    assert [(a.codigo, a.gravidade, a.arquivo) for a in avisos] == [
        ("DESCRICAO_SUBSTITUIDA", "aviso", pacote.DESCRICAO_DA_AUTOMACAO)]
    assert plano.caminhos().count(pacote.DESCRICAO_DA_AUTOMACAO) == 1
    dois = montar(plano, abrir, tmp_path / "dois.zip")
    assert dois.sha256 == um.sha256
    with zipfile.ZipFile(dois.caminho) as zf:
        assert zf.read(pacote.DESCRICAO_DA_AUTOMACAO) == gerado
