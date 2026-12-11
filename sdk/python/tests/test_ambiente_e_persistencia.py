"""Contrato 1.3 (0.13.0): o validador e a análise de requisitos conferem ``ambiente``, ``persistencia`` e
``manutencao`` contra o código. Projetos pequenos em pasta temporária; nada do projeto é executado."""

from __future__ import annotations

import textwrap
from pathlib import Path

from portal_automacoes import VERSAO_SDK
from portal_automacoes.conformidade import AVISO, ERRO, validar
from portal_automacoes.requisitos import analisar

BASE = f"""\
schema_version: '{{versao}}'
automation: {{{{id: teste.dados, name: Dados, version: 1.0.0}}}}
runtime: {{{{id: python, version: '3.12'}}}}
entrypoint: {{{{type: python-module, module: exemplo.principal}}}}
execution: {{{{mode: segundo_plano, timeout_seconds: 600}}}}
sdk: {{{{minimo: {VERSAO_SDK}}}}}
testes:
  prontidao:
  - {{{{chave: pasta, nome: Pasta, funcao: 'exemplo.prontidao:pasta'}}}}
segredos:
- {{{{chave: banco, campos: [usuario, senha]}}}}
"""

PRINCIPAL = """\
import os
import sqlite3

from portal_automacoes import Automacao


def main() -> None:
    with Automacao.conectar() as a:
        endereco = os.environ.get("SISTEMA_URL")
        usuario = os.getenv("BANCO_USUARIO")
        sqlite3.connect(a.pasta_de_dados() / "base.db")
        if a.deve_parar():
            return
        a.segredo("banco")
"""


def projeto(raiz: Path, extra: str = "", versao: str = "1.3", principal: str = PRINCIPAL, outros: dict | None = None) -> Path:
    arquivos = {
        "automation.yaml": BASE.format(versao=versao) + textwrap.dedent(extra),
        ".python-version": "3.12.10\n",
        "exemplo/__init__.py": "",
        "exemplo/principal.py": principal,
        "exemplo/prontidao.py": "from pathlib import Path\n\n\ndef pasta(t):\n    t.conferir(Path('.').is_dir(), 'a pasta', '.')\n",
        "exemplo/dados.py": "def migrar(m):\n    m.aplicar_migracoes({})\n",
        "tests/test_exemplo.py": "def test_nada():\n    pass\n",
        **(outros or {}),
    }
    for nome, conteudo in arquivos.items():
        caminho = raiz / nome
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(conteudo, encoding="utf-8")
    return raiz


def achados(raiz: Path) -> dict[str, list]:
    por_codigo: dict[str, list] = {}
    for achado in validar(raiz).achados:
        por_codigo.setdefault(achado.codigo, []).append(achado)
    return por_codigo


COMPLETO = """\
ambiente:
- {nome: SISTEMA_URL, tipo: url, padrao: 'https://sistema.exemplo'}
- {nome: BANCO_USUARIO, segredo: {chave: banco, campo: usuario}}
persistencia: {tipo: banco_local, tecnologia: sqlite, estrutura: 2, arquivos: [base.db]}
manutencao:
  validar: portal_automacoes.dados.padrao:validar
  inicializar: portal_automacoes.dados.padrao:inicializar
  backup: portal_automacoes.dados.padrao:backup
  restaurar: portal_automacoes.dados.padrao:restaurar
  migrar: exemplo.dados:migrar
"""


def test_projeto_13_completo_passa(tmp_path: Path) -> None:
    resultado = validar(projeto(tmp_path, COMPLETO))
    novos = {"VARIAVEL_NAO_DECLARADA", "VARIAVEL_SEM_USO", "VARIAVEL_SEGREDO_NAO_DECLARADO", "PERSISTENCIA_NAO_DECLARADA",
             "MANUTENCAO_INCOMPLETA", "MANUTENCAO_NAO_ENCONTRADA", "CONTRATO"}
    assert not resultado.codigos() & novos, [a.mensagem for a in resultado.achados]
    # A variável que vem do cofre não é "credencial em variável".
    assert "CREDENCIAL_EM_VARIAVEL" not in resultado.codigos()


def test_13_cobra_variavel_lida_e_banco_aberto(tmp_path: Path) -> None:
    encontrados = achados(projeto(tmp_path, """\
        ambiente:
        - {nome: SISTEMA_URL}
        - {nome: NINGUEM_LE}
        - {nome: OUTRA, segredo: {chave: nao_declarado, campo: x}}
        persistencia: {tipo: nenhuma}
        """))
    nao_declarada = encontrados["VARIAVEL_NAO_DECLARADA"]
    assert [(a.gravidade, a.arquivo) for a in nao_declarada] == [(ERRO, "exemplo/principal.py")]
    assert "BANCO_USUARIO" in nao_declarada[0].mensagem and nao_declarada[0].linha == 10
    assert {a.mensagem.split()[2] for a in encontrados["VARIAVEL_SEM_USO"]} == {"NINGUEM_LE", "OUTRA"}
    assert encontrados["VARIAVEL_SEGREDO_NAO_DECLARADO"][0].gravidade == ERRO
    persistencia = encontrados["PERSISTENCIA_NAO_DECLARADA"][0]
    assert (persistencia.gravidade, persistencia.arquivo, persistencia.linha) == (ERRO, "exemplo/principal.py", 2)


def test_13_banco_local_precisa_das_rotinas_e_elas_existirem(tmp_path: Path) -> None:
    encontrados = achados(projeto(tmp_path, """\
        ambiente:
        - {nome: SISTEMA_URL}
        - {nome: BANCO_USUARIO}
        persistencia: {tipo: banco_local, tecnologia: sqlite, arquivos: [base.db]}
        manutencao:
          validar: portal_automacoes.dados.padrao:validar
          backup: portal_automacoes.dados.padrao:nao_existe
          migrar: exemplo.dados:falta
          diagnosticar: exemplo.sumiu:diagnosticar
        """))
    assert encontrados["MANUTENCAO_INCOMPLETA"][0].gravidade == ERRO
    assert "restaurar" in encontrados["MANUTENCAO_INCOMPLETA"][0].mensagem
    faltam = sorted(a.mensagem for a in encontrados["MANUTENCAO_NAO_ENCONTRADA"])
    assert len(faltam) == 3
    assert any("nao_existe" in m and "SDK" in m for m in faltam)
    assert any("exemplo.sumiu não existe" in m for m in faltam)
    assert any("não define falta" in m for m in faltam)


def test_13_sem_ambiente_e_erro_do_contrato(tmp_path: Path) -> None:
    contrato = achados(projeto(tmp_path, "persistencia: {tipo: nenhuma}\n"))["CONTRATO"]
    assert any("ambiente" in a.mensagem for a in contrato)


def test_versoes_antigas_seguem_so_com_aviso(tmp_path: Path) -> None:
    encontrados = achados(projeto(tmp_path, versao="1.2"))
    assert "VARIAVEL_NAO_DECLARADA" not in encontrados  # sem ambiente: nada a comparar
    assert [a.gravidade for a in encontrados["PERSISTENCIA_NAO_DECLARADA"]] == [AVISO]
    assert all(a.gravidade == AVISO for lista in encontrados.values() for a in lista
               if a.codigo in {"VARIAVEL_NAO_DECLARADA", "PERSISTENCIA_NAO_DECLARADA", "MANUTENCAO_INCOMPLETA"})
    com_lista = achados(projeto(tmp_path / "b", "ambiente: [{nome: SISTEMA_URL}]\n", versao="1.2"))
    assert [a.gravidade for a in com_lista["VARIAVEL_NAO_DECLARADA"]] == [AVISO]


def test_analise_traz_o_declarado_a_persistencia_e_as_divergencias(tmp_path: Path) -> None:
    raiz = projeto(tmp_path, """\
        ambiente:
        - {nome: SISTEMA_URL, tipo: url, padrao: 'https://sistema.exemplo', validacao: {tamanho_maximo: 200}, escopo: maquina}
        - {nome: BANCO_USUARIO, segredo: {chave: banco, campo: usuario}}
        - {nome: NINGUEM_LE, obrigatorio: false}
        persistencia: {tipo: banco_local, tecnologia: sqlite, estrutura: 2, arquivos: [base.db]}
        manutencao:
          validar: portal_automacoes.dados.padrao:validar
          backup: portal_automacoes.dados.padrao:backup
        """, principal=PRINCIPAL + "\n\ndef extra():\n    import os\n    return os.environ['NAO_DECLARADA']\n")
    dados = analisar(raiz).como_dict()
    assert dados["formato"] == "biason-requisitos/1"
    variaveis = {v["nome"]: v for v in dados["variaveis"]}
    url = variaveis["SISTEMA_URL"]
    assert (url["declarada"], url["tipo"], url["padrao"], url["escopo"]) == (True, "url", "https://sistema.exemplo", "maquina")
    assert url["validacao"] == {"tamanho_maximo": 200}
    assert variaveis["BANCO_USUARIO"]["fornecida_por"] == {"segredo": "banco", "campo": "usuario"}
    assert variaveis["NAO_DECLARADA"]["declarada"] is False and variaveis["NAO_DECLARADA"]["tipo"] is None
    assert dados["persistencia"]["declarada"]["tecnologia"] == "sqlite"
    assert dados["persistencia"]["detectada"] == [{"tecnologia": "sqlite", "arquivo": "exemplo/principal.py", "linha": 2}]
    assert dados["manutencao"] == ["validar", "backup"]
    divergencias = {(d["codigo"], d["nome"]): d["gravidade"] for d in dados["divergencias"]}
    assert divergencias[("VARIAVEL_NAO_DECLARADA", "NAO_DECLARADA")] == "erro"
    assert divergencias[("VARIAVEL_SEM_USO", "NINGUEM_LE")] == "aviso"
    assert not any(c == "PERSISTENCIA_NAO_DECLARADA" for c, _ in divergencias)

    sem = analisar(projeto(tmp_path / "b", "ambiente: []\npersistencia: {tipo: nenhuma}\n")).como_dict()
    assert any(d["codigo"] == "PERSISTENCIA_NAO_DECLARADA" and d["gravidade"] == "erro" for d in sem["divergencias"])
    assert sem["persistencia"]["declarada"] == {"tipo": "nenhuma"}
