"""Como a automação inicia, lido do automation.yaml na inscrição (modo direto)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from portal_automacoes import trabalhador
from portal_automacoes.manifesto import (
    ManifestoInvalido,
    comando_de_inicio,
    comando_do_manifesto,
    declaracao_da_pasta,
    declaracao_do_manifesto,
)


@pytest.fixture(autouse=True)
def laco(monkeypatch):
    """O inscrever segue para o trabalhar (laço sem fim): aqui ele só registra com o que foi chamado."""
    chamadas = []
    monkeypatch.setattr(trabalhador, "trabalhar", lambda instancia, executar, **kw: chamadas.append((instancia, kw)))
    return chamadas


@pytest.mark.parametrize(("entrada", "comando"), [
    ({"type": "python-module", "module": "dominio_folha.pela_janela"}, "python -m dominio_folha.pela_janela"),
    ({"type": "python-function", "module": "eco", "function": "main"}, 'python -c "import eco; eco.main()"'),
    ({"type": "powershell-script", "path": "scripts/rodar.ps1"},
     "powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\rodar.ps1"),
    ({"type": "powershell-script", "path": "rodar.ps1"}, "powershell -NoProfile -ExecutionPolicy Bypass -File .\\rodar.ps1"),
    ({"type": "executable", "path": "bin/Minha Automacao.exe"}, '"bin\\Minha Automacao.exe"'),
])
def test_cada_tipo_de_entrypoint_vira_um_comando(entrada, comando) -> None:
    assert comando_do_manifesto({"entrypoint": entrada}) == comando


def test_direto_comando_vale_no_lugar_do_entrypoint() -> None:
    dados = {"entrypoint": {"type": "python-module", "module": "x"}, "direto": {"comando": " dfolha central trabalhar "}}
    assert comando_do_manifesto(dados) == "dfolha central trabalhar"


@pytest.mark.parametrize("dados", [
    [],
    {},
    {"entrypoint": {"type": "python-module", "module": "x; rm"}},
    {"entrypoint": {"type": "python-function", "module": "x"}},
    {"entrypoint": {"type": "executable", "path": "..\\fora.exe"}},
    {"entrypoint": {"type": "executable", "path": "C:\\Windows\\x.exe"}},
    {"entrypoint": {"type": "browser-playwright"}},
    {"direto": {"comando": "linha\noutra"}},
    {"direto": {"comando": "x" * 501}},
])
def test_manifesto_sem_comando_utilizavel_e_recusado(dados) -> None:
    with pytest.raises(ManifestoInvalido):
        comando_do_manifesto(dados)


def test_sem_automation_yaml_nao_ha_comando(tmp_path) -> None:
    assert comando_de_inicio(tmp_path) is None


def test_le_o_automation_yaml_da_pasta(tmp_path) -> None:
    (tmp_path / "automation.yaml").write_text("entrypoint:\n  type: python-module\n  module: eco\n", encoding="utf-8")
    assert comando_de_inicio(tmp_path) == "python -m eco"
    (tmp_path / "automation.yaml").write_text("isto: [nao fecha", encoding="utf-8")
    with pytest.raises(ManifestoInvalido):
        comando_de_inicio(tmp_path)


def _inscrever(monkeypatch, tmp_path, capsys):
    vistos = {}

    def inscrever(portal, **kw):
        vistos.update(kw)
        return SimpleNamespace(id="dri_1", status_da_inscricao="aprovada", declarar=lambda d: vistos.update(declarada=d))

    monkeypatch.setattr(trabalhador.Instancia, "inscrever", inscrever)
    assert trabalhador.main(["inscrever", "--portal", "https://portal.teste", "--codigo", "ABCD-EFGH-JKLM-NPQR",
                             "--nome", "folha", "--pasta", str(tmp_path)]) == 0
    return vistos, capsys.readouterr()


def test_inscrever_manda_o_comando_do_yaml_ao_portal(monkeypatch, tmp_path, capsys) -> None:
    (tmp_path / "automation.yaml").write_text("entrypoint:\n  type: python-module\n  module: dominio_folha.pela_janela\n",
                                              encoding="utf-8")
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert vistos["inicio"] == "python -m dominio_folha.pela_janela"
    assert vistos["versao_sdk"] == trabalhador.VERSAO_SDK  # a versão de verdade, não o padrão 0.1.0
    assert "Inicia com: python -m dominio_folha.pela_janela" in saida.out


def test_inscrever_sem_yaml_ou_com_yaml_ruim_segue_sem_comando(monkeypatch, tmp_path, capsys) -> None:
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert vistos["inicio"] is None and "Sem automation.yaml" in saida.out
    (tmp_path / "automation.yaml").write_text("entrypoint:\n  type: browser-playwright\n", encoding="utf-8")
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert vistos["inicio"] is None and "Aviso:" in saida.err


def test_inscrever_de_novo_com_o_mesmo_nome_explica_o_proximo_passo(monkeypatch, tmp_path, capsys) -> None:
    def inscrever(portal, **kw):
        raise FileExistsError(17, "já existe a credencial", str(tmp_path / "folha.json"))

    monkeypatch.setattr(trabalhador.Instancia, "inscrever", inscrever)
    assert trabalhador.main(["inscrever", "--portal", "https://portal.teste", "--codigo", "ABCD-EFGH-JKLM-NPQR",
                             "--nome", "folha", "--pasta", str(tmp_path)]) == 1
    erro = capsys.readouterr().err
    assert "já está inscrita como folha" in erro and "folha.json" in erro
    assert "portal-automacoes trabalhar --nome folha" in erro and "Traceback" not in erro


@pytest.mark.parametrize(("erro", "dica"), [
    ("recusado", "Gere um código novo no Portal"),
    ("transporte", "não localhost"),
])
def test_inscrever_com_codigo_ruim_ou_sem_portal_explica_sem_traceback(monkeypatch, tmp_path, capsys, erro, dica) -> None:
    from portal_automacoes.transporte import FalhaDeTransporte, Recusado

    def inscrever(portal, **kw):
        if erro == "recusado":
            raise Recusado("Portal recusou (401): código de inscrição inválido, vencido ou já usado")
        raise FalhaDeTransporte("Portal indisponível (URLError: recusada)")

    monkeypatch.setattr(trabalhador.Instancia, "inscrever", inscrever)
    assert trabalhador.main(["inscrever", "--portal", "https://portal.teste", "--codigo", "ABCD-EFGH-JKLM-NPQR",
                             "--nome", "folha", "--pasta", str(tmp_path)]) == 1
    assert dica in capsys.readouterr().err


def test_trabalhar_sem_credencial_explica_sem_traceback(monkeypatch, capsys) -> None:
    def carregar(nome):
        raise FileNotFoundError(2, "No such file or directory", nome)

    monkeypatch.setattr(trabalhador.Instancia, "carregar", carregar)
    assert trabalhador.main(["trabalhar", "--nome", "folha", "--", "python", "-m", "x"]) == 1
    erro = capsys.readouterr().err
    assert "não tem a credencial folha" in erro and "inscrever" in erro


YAML_COM_ENTRADAS = """
automation: {id: eco, version: 1.2.0}
entrypoint: {type: python-module, module: eco}
parametros:
- {chave: competencia, rotulo: Competência, tipo: mes_ano, obrigatorio: true}
itens:
  nome: Empresa
  chave: codigo
  atributos: {type: object, properties: {codigo: {type: string}}}
"""


def test_entradas_e_item_do_manifesto_vao_como_estao() -> None:
    assert declaracao_do_manifesto({"entrypoint": {}}) is None
    dados = {"automation": {"version": "1.2.0"}, "parametros": [{"chave": "x"}], "itens": {"nome": "Empresa"}}
    assert declaracao_do_manifesto(dados) == {"versao": "1.2.0", "parametros": [{"chave": "x"}], "itens": {"nome": "Empresa"}}


def test_inscrever_aprovada_ja_manda_as_entradas_do_yaml(monkeypatch, tmp_path, capsys) -> None:
    (tmp_path / "automation.yaml").write_text(YAML_COM_ENTRADAS, encoding="utf-8")
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert vistos["declarada"]["parametros"][0]["chave"] == "competencia"
    assert vistos["declarada"]["itens"]["atributos"]["properties"] == {"codigo": {"type": "string"}}
    assert "Entradas enviadas ao Portal: competencia; item: Empresa." in saida.out


def test_inscrever_sem_entradas_no_yaml_nao_declara(monkeypatch, tmp_path, capsys) -> None:
    (tmp_path / "automation.yaml").write_text("entrypoint:\n  type: python-module\n  module: eco\n", encoding="utf-8")
    vistos, _ = _inscrever(monkeypatch, tmp_path, capsys)
    assert "declarada" not in vistos


def test_trabalhar_sem_declaracao_usa_as_entradas_do_yaml(monkeypatch, tmp_path, capsys) -> None:
    (tmp_path / "automation.yaml").write_text(YAML_COM_ENTRADAS, encoding="utf-8")
    vistos = {}
    monkeypatch.setattr(trabalhador.Instancia, "carregar", lambda nome: "instancia")
    monkeypatch.setattr(trabalhador, "trabalhar",
                        lambda instancia, executar, declaracao=None, verificacao=None: vistos.update(d=declaracao, v=verificacao))
    assert trabalhador.main(["trabalhar", "--nome", "folha", "--pasta", str(tmp_path), "--", "python", "-m", "eco"]) == 0
    assert vistos["d"]() == declaracao_da_pasta(tmp_path) and vistos["d"]()["versao"] == "1.2.0"
    (tmp_path / "automation.yaml").unlink()  # lida a cada envio: sem o arquivo, não muda nada no Portal
    assert vistos["d"]() == {}


@pytest.mark.parametrize(("texto", "partes"), [
    ("python -m dominio_folha.pela_janela", ["python", "-m", "dominio_folha.pela_janela"]),
    ('python -c "import eco; eco.main()"', ["python", "-c", "import eco; eco.main()"]),
    (r"powershell -NoProfile -ExecutionPolicy Bypass -File scripts\rodar.ps1",
     ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", r"scripts\rodar.ps1"]),
    (r'"bin\Minha Automacao.exe"', [r"bin\Minha Automacao.exe"]),
])
def test_comando_do_yaml_em_partes_no_jeito_do_windows(texto, partes) -> None:
    assert trabalhador.partes_do_comando(texto) == partes
    assert trabalhador.partes_do_comando(comando_do_manifesto({"direto": {"comando": texto}})) == partes


def test_inscrever_com_comando_no_yaml_ja_segue_trabalhando(monkeypatch, tmp_path, capsys, laco) -> None:
    (tmp_path / "automation.yaml").write_text(YAML_COM_ENTRADAS, encoding="utf-8")
    vistos, saida = _inscrever(monkeypatch, tmp_path, capsys)
    assert len(laco) == 1 and laco[0][1]["declaracao"] is not None and laco[0][1]["verificacao"] is not None
    assert "Deixe esta janela aberta" in saida.out and "trabalhar --nome folha -- python -m eco" in saida.out


def test_inscrever_sem_yaml_ou_com_nao_trabalhar_so_inscreve(monkeypatch, tmp_path, capsys, laco) -> None:
    _inscrever(monkeypatch, tmp_path, capsys)  # sem automation.yaml: não sabe como iniciar
    (tmp_path / "automation.yaml").write_text(YAML_COM_ENTRADAS, encoding="utf-8")
    monkeypatch.setattr(trabalhador.Instancia, "inscrever", lambda portal, **kw: SimpleNamespace(
        id="dri_1", status_da_inscricao="aprovada", declarar=lambda d: {}))
    assert trabalhador.main(["inscrever", "--portal", "https://portal.teste", "--codigo", "ABCD-EFGH-JKLM-NPQR",
                             "--nome", "folha", "--pasta", str(tmp_path), "--nao-trabalhar"]) == 0
    assert laco == [] and "Para ligar: portal-automacoes trabalhar --nome folha -- python -m eco" in capsys.readouterr().out
