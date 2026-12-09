"""Testes de prontidão (``portal-automacoes prontidao``) e configuração da máquina (``a.config``): cada teste roda de
verdade, num processo próprio, num projeto pequeno em pasta temporária."""

from __future__ import annotations

import json
import socket
import textwrap
from pathlib import Path

import pytest

from portal_automacoes import Automacao, ConfiguracaoAusente
from portal_automacoes.configuracao import Configuracao
from portal_automacoes.prontidao import APROVADO, NAO_VERIFICAVEL, REPROVADO, rodar
from portal_automacoes.trabalhador import main

MANIFESTO = """\
schema_version: '1.2'
automation: {id: teste.prontidao, name: Prontidão, version: 1.0.0}
runtime: {id: python, version: '3.12'}
entrypoint: {type: python-module, module: exemplo.principal}
execution: {mode: segundo_plano, timeout_seconds: 60}
"""


def projeto(pasta: Path, extra_yaml: str = "", prontidao_py: str = "", outros: dict[str, str] | None = None) -> Path:
    arquivos = {
        "automation.yaml": MANIFESTO + textwrap.dedent(extra_yaml),
        "exemplo/__init__.py": "",
        "exemplo/principal.py": "def main():\n    pass\n",
        "exemplo/prontidao.py": textwrap.dedent(prontidao_py),
        **(outros or {}),
    }
    for nome, conteudo in arquivos.items():
        caminho = pasta / nome
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(conteudo, encoding="utf-8")
    return pasta


def por_chave(resultado: dict) -> dict[str, dict]:
    return {t["chave"]: t for t in resultado["testes"]}


TRES_TESTES = """\
testes:
  prontidao:
  - {chave: passa, nome: Passa, funcao: 'exemplo.prontidao:passa'}
  - {chave: falha, nome: Falha, funcao: 'exemplo.prontidao:falha'}
  - {chave: manual, nome: Manual, funcao: 'exemplo.prontidao:manual'}
"""
FUNCOES = """\
from pathlib import Path


def passa(t):
    t.conferir(Path(".").is_dir(), "a pasta existe", ".")


def falha(t):
    t.conferir(Path("nao-existe.exe").is_file(), "nao-existe.exe instalado", "não encontrado")


def manual(t):
    t.nao_verificavel("o certificado só se confere com a pessoa na máquina")
"""


def test_aprovado_reprovado_e_nao_verificavel(tmp_path: Path) -> None:
    resultado = rodar(projeto(tmp_path, TRES_TESTES, FUNCOES), evidencias=tmp_path / "ev")
    testes = por_chave(resultado)
    assert testes["passa"]["situacao"] == APROVADO
    assert testes["passa"]["conferencias"] == [{"esperado": "a pasta existe", "obtido": ".", "ok": True}]
    assert testes["falha"]["situacao"] == REPROVADO
    assert (testes["falha"]["esperado"], testes["falha"]["obtido"]) == ("nao-existe.exe instalado", "não encontrado")
    assert testes["manual"]["situacao"] == NAO_VERIFICAVEL
    assert "certificado" in testes["manual"]["erro"]
    assert testes["padrao.entrada"]["situacao"] == APROVADO
    # Obrigatório sem conferência automática nunca conta como aprovado.
    assert resultado["pronto"] is False
    assert resultado["resumo"] == "Não pronta: 1 reprovado(s): falha; 1 sem conferência automática: manual."


def test_teste_que_nao_confere_nada_e_reprovado(tmp_path: Path) -> None:
    yaml_ = "testes:\n  prontidao:\n  - {chave: vazio, nome: Vazio, funcao: 'exemplo.prontidao:vazio'}\n"
    resultado = rodar(projeto(tmp_path, yaml_, "def vazio(t):\n    return True\n"), so=["vazio"])
    vazio = por_chave(resultado)["vazio"]
    assert vazio["situacao"] == REPROVADO and "sem conferir nada" in vazio["erro"]
    assert resultado["pronto"] is False


def test_teste_que_trava_e_reprovado_pelo_tempo(tmp_path: Path) -> None:
    yaml_ = "testes:\n  prontidao:\n  - {chave: trava, nome: Trava, funcao: 'exemplo.prontidao:trava', tempo_limite_s: 1}\n"
    resultado = rodar(projeto(tmp_path, yaml_, "import time\n\n\ndef trava(t):\n    time.sleep(30)\n"), so=["trava"])
    trava = por_chave(resultado)["trava"]
    assert trava["situacao"] == REPROVADO and trava["erro"] == "passou do tempo limite (1 s)"
    assert trava["duracao_ms"] < 15000


def test_opcional_que_falha_nao_impede_e_aparece_no_resumo(tmp_path: Path) -> None:
    yaml_ = """\
    testes:
      prontidao:
      - {chave: passa, nome: Passa, funcao: 'exemplo.prontidao:passa'}
      - {chave: falha, nome: Falha, funcao: 'exemplo.prontidao:falha', obrigatorio: false}
    """
    resultado = rodar(projeto(tmp_path, yaml_, FUNCOES), so=["passa", "falha"])
    assert resultado["pronto"] is True
    assert resultado["resumo"] == "Pronta: 1 de 2 teste(s) passaram (opcionais sem passar: falha)."


def test_erro_dentro_do_teste_vira_reprovacao_com_o_motivo(tmp_path: Path) -> None:
    yaml_ = "testes:\n  prontidao:\n  - {chave: quebra, nome: Quebra, funcao: 'exemplo.prontidao:quebra'}\n"
    resultado = rodar(projeto(tmp_path, yaml_, "def quebra(t):\n    raise OSError('acesso negado')\n"), so=["quebra"])
    assert por_chave(resultado)["quebra"]["erro"] == "OSError: acesso negado"


CONFIGURACAO = """\
configuracao:
- {chave: pasta_dominio, rotulo: Pasta da Domínio, tipo: pasta, obrigatorio: true}
- {chave: tentativas, rotulo: Tentativas, tipo: inteiro, padrao: 3}
testes:
  prontidao:
  - {chave: le_config, nome: Lê a configuração, funcao: 'exemplo.prontidao:le_config'}
"""
LE_CONFIG = """\
def le_config(t):
    t.conferir(t.config("pasta_dominio") == "D:/Contabil", "pasta_dominio = D:/Contabil", t.config("pasta_dominio"))
    t.conferir(t.config("tentativas") == 3, "tentativas = 3 (padrão do yaml)", t.config("tentativas"))
"""


def test_configuracao_obrigatoria_sem_valor_reprova(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PORTAL_CONFIGURACAO_ARQUIVO", raising=False)
    monkeypatch.delenv("PORTAL_CONFIG_PASTA_DOMINIO", raising=False)
    resultado = rodar(projeto(tmp_path, CONFIGURACAO, LE_CONFIG))
    testes = por_chave(resultado)
    assert testes["padrao.configuracao"]["situacao"] == REPROVADO
    assert testes["padrao.configuracao"]["obtido"] == "sem valor"
    assert testes["le_config"]["situacao"] == REPROVADO and "pasta_dominio" in testes["le_config"]["erro"]


def test_configuracao_da_maquina_vem_do_arquivo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PORTAL_CONFIG_PASTA_DOMINIO", raising=False)
    arquivo = tmp_path / "config.json"
    arquivo.write_text(json.dumps({"pasta_dominio": "D:/Contabil"}), encoding="utf-8")
    resultado = rodar(projeto(tmp_path / "p", CONFIGURACAO, LE_CONFIG), configuracao=arquivo)
    testes = por_chave(resultado)
    assert testes["padrao.configuracao"]["situacao"] == APROVADO
    assert testes["le_config"]["situacao"] == APROVADO, testes["le_config"]
    assert resultado["pronto"] is True


def test_acessos_conferem_a_conexao(tmp_path: Path) -> None:
    servidor = socket.socket()
    servidor.bind(("127.0.0.1", 0))
    servidor.listen()
    aberta = servidor.getsockname()[1]
    fechada_sock = socket.socket()
    fechada_sock.bind(("127.0.0.1", 0))
    fechada = fechada_sock.getsockname()[1]
    fechada_sock.close()
    try:
        yaml_ = f"requisitos:\n  acessos: ['127.0.0.1:{aberta}', '127.0.0.1:{fechada}']\n"
        resultado = rodar(projeto(tmp_path, yaml_), so=["padrao.acessos"])
    finally:
        servidor.close()
    acessos = por_chave(resultado)["padrao.acessos"]
    assert acessos["situacao"] == REPROVADO
    assert [c["ok"] for c in acessos["conferencias"]] == [True, False]


def test_dependencia_nao_instalada(tmp_path: Path) -> None:
    pyproject = '[project]\nname = "x"\nversion = "1"\ndependencies = ["pacote-que-nao-existe-xyz>=1", "pytest>=1"]\n'
    resultado = rodar(projeto(tmp_path, outros={"pyproject.toml": pyproject}), so=["padrao.dependencias"])
    dependencias = por_chave(resultado)["padrao.dependencias"]
    assert dependencias["situacao"] == REPROVADO
    assert dependencias["conferencias"][0] == {"esperado": "pacote-que-nao-existe-xyz>=1 instalado",
                                               "obtido": "não instalado", "ok": False}
    assert dependencias["conferencias"][1]["ok"] is True


def test_comando_sai_com_1_e_imprime_o_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pasta = projeto(tmp_path, TRES_TESTES, FUNCOES)
    assert main(["prontidao", str(pasta), "--json", "--so", "passa"]) == 0
    assert json.loads(capsys.readouterr().out)["pronto"] is True
    assert main(["prontidao", str(pasta), "--so", "falha"]) == 1
    assert "FALHA  falha: Falha" in capsys.readouterr().out
    assert main(["prontidao", str(tmp_path / "sem-projeto")]) == 2


def test_a_config_na_automacao(tmp_path: Path) -> None:
    pasta = projeto(tmp_path, CONFIGURACAO)
    ambiente = {"PORTAL_MODO": "desligado", "PORTAL_FILA_DIR": str(tmp_path / "fila"),
                "PORTAL_PASTA_DA_AUTOMACAO": str(pasta)}
    a = Automacao.conectar(ambiente=ambiente)
    with pytest.raises(ConfiguracaoAusente, match="pasta_dominio"):
        a.config("pasta_dominio")
    assert a.config("pasta_dominio", None) is None
    assert a.config("tentativas") == 3
    with pytest.raises(KeyError, match="nao_declarada"):
        a.config("nao_declarada")
    b = Automacao.conectar(ambiente={**ambiente, "PORTAL_CONFIG_PASTA_DOMINIO": "E:/Dominio", "PORTAL_CONFIG_TENTATIVAS": "5"})
    assert (b.config("pasta_dominio"), b.config("tentativas")) == ("E:/Dominio", 5)


def test_arquivo_da_maquina_vence_variavel_e_padrao(tmp_path: Path) -> None:
    pasta = projeto(tmp_path, CONFIGURACAO)
    arquivo = tmp_path / "maquina.json"
    arquivo.write_text(json.dumps({"tentativas": 7}), encoding="utf-8")
    config = Configuracao.da_pasta(pasta, ambiente={"PORTAL_CONFIG_TENTATIVAS": "5"}, arquivo=arquivo)
    assert (config.valor("tentativas"), config.origem("tentativas")) == (7, "arquivo")
    assert config.faltando() == ["pasta_dominio"]
