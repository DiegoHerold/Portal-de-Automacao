"""``portal-automacoes nova``: o projeto gerado já sai no padrão, com testes passando e rodando sem o Portal."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from portal_automacoes import VERSAO_SDK
from portal_automacoes.conformidade import validar
from portal_automacoes.modelo import ModeloInvalido, criar, nome_do_pacote
from portal_automacoes.testar import job_de_exemplo, rodar
from portal_automacoes.trabalhador import main

RAIZ_SDK = Path(__file__).resolve().parents[1]


@pytest.fixture
def com_sdk_no_caminho(monkeypatch: pytest.MonkeyPatch) -> None:
    """Os processos filhos (pytest do projeto, a automação) acham o SDK deste repositório."""
    atual = os.environ.get("PYTHONPATH")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, [str(RAIZ_SDK), atual])))


def test_projeto_gerado_passa_no_validar_nos_testes_dele_e_roda_sem_o_portal(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "folha_teste"
    criados = criar(pasta, nome="Folha · Teste", item="Empresa", modo="tela", python="3.12")
    nomes = {c.relative_to(pasta).as_posix() for c in criados}
    assert {"automation.yaml", "pyproject.toml", ".python-version", "folha_teste/principal.py", "tests/test_principal.py",
            "tests/job_exemplo.json", "docs/etapas.md", "README.md", ".gitignore"} <= nomes

    resultado = validar(pasta)
    assert resultado.achados == [], [a.como_dict() for a in resultado.achados]
    manifesto = yaml.safe_load((pasta / "automation.yaml").read_text(encoding="utf-8"))
    assert manifesto["automation"] == {"id": "folha_teste", "name": "Folha · Teste", "version": "0.1.0",
                                       "description": "Folha · Teste, item por item."}
    assert manifesto["execution"]["mode"] == "tela" and manifesto["sdk"] == {"minimo": VERSAO_SDK}

    testes = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=pasta,
                            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    assert testes.returncode == 0, testes.stdout + testes.stderr

    job, _ = job_de_exemplo(pasta, None)
    rodada = rodar(pasta, job, tempo_limite_s=120)
    assert rodada.ok, [(c.nome, c.detalhe) for c in rodada.conferencias if not c.ok]
    assert rodada.situacao == "ok"
    itens = {e["payload"]["item"]: e["payload"]["situacao"] for e in rodada.eventos if e["type"] == "item.concluido"}
    assert itens == {"1": "ok", "2": "ignorado"}


def test_rodada_que_falha_e_apontada(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "quebrada"
    criar(pasta)
    rodada = rodar(pasta, {"parametros": {}, "itens": [{"chave": "1"}, {"chave": "2"}]}, tempo_limite_s=120)
    falhas = {c.nome: c.detalhe for c in rodada.conferencias if not c.ok}
    assert "Terminou bem" in falhas  # sem competência nenhum item dá certo: a execução termina com erro
    assert rodada.situacao == "erro"


def test_etapa_fora_do_manifesto_e_apontada_na_rodada(tmp_path: Path, com_sdk_no_caminho: None) -> None:
    pasta = tmp_path / "etapa_fora"
    criar(pasta)
    principal = pasta / "etapa_fora" / "principal.py"
    principal.write_text(principal.read_text(encoding="utf-8").replace('    with a.etapa("processar"):',
                                                                     '    with a.etapa("outra"):'), encoding="utf-8")
    job, _ = job_de_exemplo(pasta, None)
    rodada = rodar(pasta, job, tempo_limite_s=120)
    falhas = {c.nome: c.detalhe for c in rodada.conferencias if not c.ok}
    assert falhas == {"Etapas usadas estão declaradas": "não declaradas: outra"}


def test_pasta_com_arquivos_nao_e_sobrescrita(tmp_path: Path) -> None:
    (tmp_path / "existe").mkdir()
    (tmp_path / "existe" / "algo.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ModeloInvalido, match="já tem arquivos"):
        criar(tmp_path / "existe")
    assert sorted(p.name for p in (tmp_path / "existe").iterdir()) == ["algo.txt"]


@pytest.mark.parametrize("opcoes,mensagem", [({"id_": "Maiuscula"}, "id inválido"), ({"modo": "isolada"}, "modo inválido"),
                                             ({"python": "3"}, "versão do Python")])
def test_opcoes_invalidas_sao_recusadas(tmp_path: Path, opcoes: dict, mensagem: str) -> None:
    with pytest.raises(ModeloInvalido, match=mensagem):
        criar(tmp_path / "x", **opcoes)


def test_nome_da_pasta_vira_pacote_valido() -> None:
    assert nome_do_pacote("Integração Contábil") == "integracao_contabil"
    assert nome_do_pacote("2026-folha") == "automacao_2026_folha"


def test_comando_nova(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["nova", str(tmp_path / "pelo_comando"), "--nome", "Pelo comando", "--item", "Empresa"]) == 0
    assert "portal-automacoes conferir" in capsys.readouterr().out
    assert json.loads((tmp_path / "pelo_comando" / "tests" / "job_exemplo.json").read_text(encoding="utf-8"))["itens"]
    assert main(["nova", str(tmp_path / "pelo_comando")]) == 2


def test_comando_testar_com_rodar(tmp_path: Path, com_sdk_no_caminho: None, capsys: pytest.CaptureFixture[str]) -> None:
    pasta = tmp_path / "pelo_testar"
    criar(pasta)
    assert main(["testar", str(pasta), "--rodar", "--sem-pytest"]) == 0
    saida = capsys.readouterr().out
    assert "Tudo no padrão" in saida and "Tudo certo: pode publicar." in saida
    (pasta / "pelo_testar" / "principal.py").write_text("print('sem SDK')\n", encoding="utf-8")
    assert main(["testar", str(pasta), "--rodar", "--sem-pytest"]) == 1  # o validar já barra: SDK_NAO_USADO
