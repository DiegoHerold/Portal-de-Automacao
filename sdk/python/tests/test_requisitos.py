"""A análise de requisitos (0.12.0): só o que tem evidência no projeto, com a origem; nada executado."""

from __future__ import annotations

from pathlib import Path

from portal_automacoes.requisitos import analisar, campo_da_variavel, variavel_da_plataforma

MANIFESTO = """\
schema_version: '1.2'
id: exemplo.robo
name: Robô de exemplo
version: 1.0.0
runtime: {id: python, version: '3.12'}
entrypoint: {type: python-module, module: robo.principal}
execution: {mode: tela, timeout_seconds: 600}
segredos:
  - chave: portal_x
    campos: [usuario, senha]
configuracao:
  - chave: pasta_saida
    rotulo: Pasta de saída
    tipo: pasta
    obrigatorio: true
testes:
  prontidao:
    - chave: programa
      nome: Programa instalado
      funcao: robo.prontidao:programa
"""


def _projeto(raiz: Path) -> Path:
    (raiz / "src" / "robo").mkdir(parents=True)
    (raiz / "automation.yaml").write_text(MANIFESTO, encoding="utf-8")
    (raiz / ".python-version").write_text("3.12.10\n", encoding="utf-8")
    (raiz / ".env.example").write_text(
        "# ---- Banco ----\n"
        "# Usuário do banco (obrigatório)\n"
        "BANCO_USUARIO=fulano\n"
        "BANCO_SENHA=troque\n"
        "# Destino dos avisos\n"
        "EMAIL_AVISOS=a@b.c\n"
        "# ---- Gravação: não é usado no fluxo ----\n"
        "GRAVADOR_TOKEN=x\n"
        "# PORTAL_URL=https://nao-e-requisito\n",
        encoding="utf-8")
    (raiz / "src" / "robo" / "__init__.py").write_text("", encoding="utf-8")
    (raiz / "src" / "robo" / "principal.py").write_text(
        "import os\nfrom pathlib import Path\nfrom portal_automacoes import Automacao\nfrom . import acessos\n"
        "RAIZ = Path(__file__).resolve().parents[2]\n"
        "OBRIGATORIA = os.environ['CHAVE_DO_MODULO']\n"
        "def rodar(a):\n"
        "    os.environ.get('EMAIL_AVISOS')\n"
        "    os.getenv('PATH')\n"
        "    a.segredo('portal_x', 'usuario')\n"
        "    a.config('pasta_saida')\n"
        "    a.config('nao_declarada')\n"
        "    (RAIZ / 'dados').mkdir(exist_ok=True)\n",
        encoding="utf-8")
    (raiz / "src" / "robo" / "acessos.py").write_text(
        "MAPA = {'banco': {'usuario': 'BANCO_USUARIO', 'senha': 'BANCO_SENHA'}}\n"
        "def pegar(a):\n"
        "    return getattr(a, 'segredo')\n",
        encoding="utf-8")
    (raiz / "src" / "robo" / "prontidao.py").write_text("def programa(t):\n    t.conferir(True, 'ok')\n", encoding="utf-8")
    (raiz / "src" / "robo" / "gravar.py").write_text(  # ferramenta de desenvolvimento: ninguém da execução importa
        "import os\ndef gravar():\n    return os.environ['GRAVADOR_TOKEN']\n", encoding="utf-8")
    (raiz / "tests").mkdir()
    (raiz / "tests" / "test_robo.py").write_text("import os\nos.environ['SO_NO_TESTE']\n", encoding="utf-8")
    return raiz


def test_variaveis_com_origem_obrigatoriedade_e_o_que_vem_de_segredo(tmp_path: Path) -> None:
    d = analisar(_projeto(tmp_path)).como_dict()
    variaveis = {v["nome"]: v for v in d["variaveis"]}

    assert "SO_NO_TESTE" not in variaveis  # testes não rodam na máquina
    assert "PATH" not in variaveis and "PORTAL_URL" not in variaveis  # do Windows e da plataforma
    assert variaveis["CHAVE_DO_MODULO"]["obrigatorio"] is True  # os.environ[...] no nível do módulo
    assert variaveis["CHAVE_DO_MODULO"]["na_execucao"] is True
    assert variaveis["EMAIL_AVISOS"]["obrigatorio"] is None  # não dá para saber: a pessoa decide
    assert variaveis["EMAIL_AVISOS"]["descricao"] == "Destino dos avisos"
    assert {(o["arquivo"], o["tipo"]) for o in variaveis["EMAIL_AVISOS"]["origens"]} == {
        (".env.example", "exemplo"), ("src/robo/principal.py", "codigo")}
    assert variaveis["BANCO_SENHA"]["sensivel"] is True
    assert variaveis["BANCO_USUARIO"]["fornecida_por"] == {"segredo": "banco", "campo": "usuario"}
    assert variaveis["BANCO_SENHA"]["fornecida_por"] == {"segredo": "banco", "campo": "senha"}
    assert variaveis["GRAVADOR_TOKEN"]["obrigatorio"] is False  # a seção diz que não é usado
    assert variaveis["GRAVADOR_TOKEN"]["na_execucao"] is False  # e só a ferramenta de gravação lê


def test_segredos_configuracao_maquina_e_divergencias(tmp_path: Path) -> None:
    d = analisar(_projeto(tmp_path)).como_dict()
    segredos = {s["chave"]: s for s in d["segredos"]}
    assert segredos["portal_x"]["declarado"] is True and segredos["portal_x"]["obrigatorio"] is True
    assert segredos["banco"] == {**segredos["banco"], "declarado": False, "obrigatorio": None,
                                 "campos": ["usuario", "senha"]}
    configuracao = {c["chave"]: c for c in d["configuracao"]}
    assert configuracao["pasta_saida"]["declarada"] and configuracao["pasta_saida"]["no_codigo"]
    assert configuracao["nao_declarada"]["declarada"] is False
    assert d["python"]["exata"] == "3.12.10"
    assert d["execucao"] == {"modo": "tela", "sessao_interativa": True, "tempo_limite_s": 600}
    codigos = {x["codigo"] for x in d["divergencias"]}
    assert {"SEGREDO_NAO_DECLARADO", "CONFIGURACAO_NAO_DECLARADA", "GRAVA_NA_PASTA_DO_CODIGO",
            "VARIAVEL_FORA_DA_EXECUCAO"} <= codigos
    gravacao = next(x for x in d["divergencias"] if x["codigo"] == "GRAVA_NA_PASTA_DO_CODIGO")
    assert gravacao["nome"] == "src/robo/principal.py" and "RAIZ" in gravacao["mensagem"]


def test_nada_e_executado(tmp_path: Path) -> None:
    raiz = _projeto(tmp_path)
    (raiz / "src" / "robo" / "principal.py").write_text("raise SystemExit('rodou!')\n", encoding="utf-8")
    analisar(raiz)  # só lê a árvore sintática: nada do projeto roda


def test_nomes_auxiliares() -> None:
    assert variavel_da_plataforma("PORTAL_JOB_ID") and variavel_da_plataforma("Path")
    assert not variavel_da_plataforma("DOMINIO_DB_USER")
    assert campo_da_variavel("DOMINIO_DB_USER") == "dominio_db_user"
    assert campo_da_variavel("1X") == "v_1x"
