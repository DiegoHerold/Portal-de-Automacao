"""Cadastro do ``direto.cadastro`` e o teste de conexão que o ``trabalhar`` faz ao ligar (modo direto)."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from portal_automacoes import trabalhador
from portal_automacoes.manifesto import CadastroIndisponivel, ManifestoInvalido, cadastro_do_manifesto, ler_cadastro
from portal_automacoes.trabalhador import LeituraDaPasta, verificar_maquina

PYTHON = f'"{sys.executable}"'
EMPRESAS = '[{"chave": "5066", "rotulo": "Empresa 5066", "atributos": {"codigo": "5066"}}]'


@pytest.fixture(autouse=True)
def laco(monkeypatch):
    """O inscrever segue para o trabalhar (laço sem fim): aqui ele só registra com o que foi chamado."""
    chamadas = []
    monkeypatch.setattr(trabalhador, "trabalhar", lambda instancia, executar, **kw: chamadas.append((instancia, kw)))
    return chamadas


def _yaml(pasta, cadastro: str | None) -> None:
    linhas = ["automation: {id: eco, version: 1.0.0}", "entrypoint: {type: python-module, module: eco}",
              "parametros:", "- {chave: competencia, rotulo: Competência, tipo: mes_ano}",
              "itens: {nome: Empresa, chave: codigo}"]
    if cadastro is not None:
        linhas.append(f"direto: {{cadastro: '{cadastro}'}}")
    (pasta / "automation.yaml").write_text("\n".join(linhas) + "\n", encoding="utf-8")


def _script(pasta, corpo: str) -> str:
    (pasta / "cadastro.py").write_text(corpo, encoding="utf-8")
    return f"{PYTHON} cadastro.py"


def test_comando_do_cadastro_so_de_uma_linha() -> None:
    assert cadastro_do_manifesto({}) is None and cadastro_do_manifesto({"direto": {"comando": "x"}}) is None
    assert cadastro_do_manifesto({"direto": {"cadastro": " python -m eco.cadastro "}}) == "python -m eco.cadastro"
    for ruim in ("", "a\nb", 3, "x" * 501):
        with pytest.raises(ManifestoInvalido):
            cadastro_do_manifesto({"direto": {"cadastro": ruim}})


def test_le_a_lista_impressa_mesmo_com_avisos_antes(tmp_path) -> None:
    comando = _script(tmp_path, f"print('carregando o .env...')\nprint('{EMPRESAS}')\n")
    assert ler_cadastro(comando, tmp_path) == [{"chave": "5066", "rotulo": "Empresa 5066", "atributos": {"codigo": "5066"}}]
    comando = _script(tmp_path, f"import json\nprint(json.dumps({{'tabela': {EMPRESAS}}}))\n")
    assert ler_cadastro(comando, tmp_path)[0]["chave"] == "5066"


@pytest.mark.parametrize(("corpo", "trecho"), [
    ("import sys\nprint('sem empresas.db', file=sys.stderr)\nsys.exit(2)\n", "saiu com 2: sem empresas.db"),
    ("print('nada de JSON')\n", "não imprimiu uma lista JSON"),
    ("print('[1, 2]')\n", "não imprimiu uma lista JSON"),
])
def test_cadastro_que_falha_explica(tmp_path, corpo, trecho) -> None:
    with pytest.raises(CadastroIndisponivel, match=trecho):
        ler_cadastro(_script(tmp_path, corpo), tmp_path)


def test_declaracao_leva_o_cadastro_e_falha_dele_nao_derruba_as_entradas(tmp_path) -> None:
    _yaml(tmp_path, _script(tmp_path, f"print('{EMPRESAS}')\n"))
    leitura = LeituraDaPasta(tmp_path)
    declaracao = leitura.declaracao()
    assert declaracao["parametros"][0]["chave"] == "competencia" and len(declaracao["tabela"]) == 1
    assert leitura.cadastro[0] is True and leitura.cadastro[1].startswith("1 registro(s) lido(s)")
    _yaml(tmp_path, _script(tmp_path, "raise SystemExit(5)\n"))
    declaracao = leitura.declaracao()
    assert "tabela" not in declaracao and declaracao["itens"]["nome"] == "Empresa"
    assert leitura.cadastro == (False, "o comando do cadastro saiu com 5: ")


def test_verificar_maquina_acha_programa_e_modulo(tmp_path) -> None:
    _yaml(tmp_path, None)
    leitura = LeituraDaPasta(tmp_path)
    leitura.declaracao()
    certo = verificar_maquina([sys.executable, "-m", "json.tool"], tmp_path, leitura)
    assert [(v["nome"], v["ok"]) for v in certo] == [
        ("Portal responde", True), (f"Programa {sys.executable}", True), ("Módulo json.tool", True), ("automation.yaml", True)]
    sem_modulo = verificar_maquina([sys.executable, "-m", "nao_existe_xyz.pela_janela"], tmp_path)
    assert sem_modulo[2]["ok"] is False and "não acha nao_existe_xyz.pela_janela" in sem_modulo[2]["detalhe"]
    sem_programa = verificar_maquina(["programa-que-nao-existe-xyz", "-m", "eco"], tmp_path)
    assert sem_programa[1]["ok"] is False and len(sem_programa) == 2  # sem programa, nem procura o módulo



def test_job_roda_o_mesmo_programa_que_o_teste_conferiu(monkeypatch, tmp_path) -> None:
    """No Windows, ``python`` sem caminho no processo filho achava o Python global (o de baixo da .venv), não o da
    PATH: o teste de conexão passava e o job não achava o módulo. O job agora roda o caminho completo, na pasta."""
    from portal_automacoes.instancia import Job

    venv = tmp_path / ".venv" / "Scripts" / "python.exe"
    monkeypatch.setattr(trabalhador.shutil, "which", lambda nome: str(venv) if nome == "python" else None)
    rodados = []
    monkeypatch.setattr(trabalhador.subprocess, "run",
                        lambda comando, **kw: rodados.append((comando, kw["cwd"])) or SimpleNamespace(returncode=0))
    job = Job("tsk_1", "exe_1", "t", 1, {}, [])
    assert trabalhador.rodar_comando(["python", "-m", "eco.pela_janela"], job, {}, pasta=tmp_path) == 0
    assert rodados == [([str(venv), "-m", "eco.pela_janela"], str(tmp_path))]
    assert verificar_maquina(["python", "-m", "eco"], tmp_path)[1]["detalhe"] == str(venv)  # o mesmo do teste

def test_inscrever_manda_o_cadastro_junto(monkeypatch, tmp_path, capsys) -> None:
    _yaml(tmp_path, _script(tmp_path, f"print('{EMPRESAS}')\n"))
    vistos = {}
    monkeypatch.setattr(trabalhador.Instancia, "inscrever", lambda portal, **kw: SimpleNamespace(
        id="dri_1", status_da_inscricao="aprovada", declarar=lambda d: vistos.update(d=d)))
    assert trabalhador.main(["inscrever", "--portal", "https://portal.teste", "--codigo", "ABCD-EFGH-JKLM-NPQR",
                             "--nome", "folha", "--pasta", str(tmp_path)]) == 0
    assert len(vistos["d"]["tabela"]) == 1
    assert "Entradas enviadas ao Portal: competencia; item: Empresa; cadastro: 1 registro(s)." in capsys.readouterr().out


def test_trabalhar_faz_o_teste_com_o_comando_da_automacao(monkeypatch, tmp_path) -> None:
    _yaml(tmp_path, None)
    vistos = {}
    monkeypatch.setattr(trabalhador.Instancia, "carregar", lambda nome: "instancia")
    monkeypatch.setattr(trabalhador, "trabalhar", lambda instancia, executar, declaracao=None, verificacao=None:
                        vistos.update(d=declaracao, v=verificacao))
    assert trabalhador.main(["trabalhar", "--nome", "folha", "--pasta", str(tmp_path), "--",
                             sys.executable, "-m", "json.tool"]) == 0
    vistos["d"]()
    assert [v["nome"] for v in vistos["v"]()][2:] == ["Módulo json.tool", "automation.yaml"]
