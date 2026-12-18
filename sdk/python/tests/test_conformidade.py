"""Validador de conformidade (``portal-automacoes validar``): cada regra com um projeto pequeno em pasta temporária."""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

from portal_automacoes import VERSAO_SDK
from portal_automacoes.conformidade import ERRO, validar
from portal_automacoes.conformidade.projeto import ler, ler_codigo
from portal_automacoes.conformidade.regras import contrato
from portal_automacoes.trabalhador import main

RAIZ_REPO = Path(__file__).resolve().parents[3]

MANIFESTO = f"""\
# Manifesto de teste: comentário que o --corrigir precisa manter.
schema_version: '1.2'
automation:
  id: teste.exemplo
  name: Exemplo
  version: 1.0.0
runtime:
  id: python
  version: '3.12'
entrypoint:
  type: python-module
  module: exemplo.principal
execution:
  mode: segundo_plano
  timeout_seconds: 600
etapas:
- chave: ler
  nome: Ler
sdk:
  minimo: {VERSAO_SDK}
testes:
  prontidao:
  - chave: pasta
    nome: A pasta existe
    funcao: exemplo.prontidao:pasta
"""

PRONTIDAO = """from pathlib import Path


def pasta(t):
    t.conferir(Path(".").is_dir(), "a pasta existe", ".")
"""

PRINCIPAL = """\
from portal_automacoes import Automacao


def main() -> None:
    with Automacao.conectar() as a:
        with a.etapa("ler"):
            if a.deve_parar():
                return


if __name__ == "__main__":
    main()
"""

PYPROJECT = f"""\
[project]
name = "exemplo"
version = "1.0.0"
requires-python = ">=3.10"
dependencies = [
    "portal-automacoes-sdk>={VERSAO_SDK}",
]
"""


def projeto(pasta: Path) -> Path:
    """Um projeto no padrão: o validador não acha nada nele."""
    arquivos = {
        "automation.yaml": MANIFESTO,
        ".python-version": "3.12\n",
        "pyproject.toml": PYPROJECT,
        "exemplo/__init__.py": "",
        "exemplo/principal.py": PRINCIPAL,
        "exemplo/prontidao.py": PRONTIDAO,
        "tests/test_principal.py": "def test_nada():\n    assert True\n",
    }
    for nome, conteudo in arquivos.items():
        caminho = pasta / nome
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(textwrap.dedent(conteudo), encoding="utf-8")
    return pasta


def com(pasta: Path, arquivos: dict[str, str | None]) -> Path:
    """Projeto no padrão com ``arquivos`` trocados (``None`` apaga)."""
    projeto(pasta)
    for nome, conteudo in arquivos.items():
        caminho = pasta / nome
        if conteudo is None:
            caminho.unlink()
        else:
            caminho.parent.mkdir(parents=True, exist_ok=True)
            caminho.write_text(textwrap.dedent(conteudo), encoding="utf-8")
    return pasta


def codigos(resultado) -> set[str]:
    return {a.codigo for a in resultado.achados}


def achado(resultado, codigo: str):
    return next(a for a in resultado.achados if a.codigo == codigo)


def test_projeto_no_padrao_nao_tem_achado(tmp_path: Path) -> None:
    resultado = validar(projeto(tmp_path))
    assert resultado.achados == [], [a.como_dict() for a in resultado.achados]
    assert resultado.ok
    assert resultado.automacao == {"id": "teste.exemplo", "name": "Exemplo", "version": "1.0.0"}


# -- manifesto e contrato ----------------------------------------------------------------------------------------

def test_sem_manifesto_e_erro_e_aponta_o_json_antigo(tmp_path: Path) -> None:
    resultado = validar(com(tmp_path, {"automation.yaml": None, "portal/automacao.json": "{}"}))
    falta = achado(resultado, "MANIFESTO_AUSENTE")
    assert falta.gravidade == ERRO and "portal/automacao.json" in falta.sugestao
    assert not resultado.ok


def test_yaml_quebrado_diz_a_linha(tmp_path: Path) -> None:
    resultado = validar(com(tmp_path, {"automation.yaml": "schema_version: '1.1'\nautomation:\n  id: [sem fechar\n"}))
    ilegivel = achado(resultado, "MANIFESTO_ILEGIVEL")
    assert ilegivel.arquivo == "automation.yaml" and ilegivel.linha is not None


def test_erro_de_contrato_diz_o_campo_a_linha_e_o_que_falta(tmp_path: Path) -> None:
    texto = MANIFESTO.replace("  mode: segundo_plano\n", "").replace("  module: exemplo.principal\n", "")
    resultado = validar(com(tmp_path, {"automation.yaml": texto}))
    erros = [a for a in resultado.achados if a.codigo == "CONTRATO"]
    mensagens = " | ".join(a.mensagem for a in erros)
    assert "execution: falta o mode" in mensagens
    assert "entrypoint: falta module" in mensagens
    linhas = texto.splitlines()
    execucao = next(a for a in erros if a.mensagem.startswith("execution"))
    assert linhas[execucao.linha - 1].startswith("execution:")


def test_manifesto_duplicado_e_aviso(tmp_path: Path) -> None:
    resultado = validar(com(tmp_path, {"portal/automacao.json": "{}"}))
    assert achado(resultado, "MANIFESTO_DUPLICADO").arquivo == "portal/automacao.json"
    assert resultado.ok


@pytest.mark.parametrize("pasta_exemplos", ["valid", "invalid"])
def test_contrato_do_sdk_concorda_com_os_exemplos_do_portal(tmp_path: Path, pasta_exemplos: str) -> None:
    exemplos = sorted((RAIZ_REPO / "contracts" / "examples" / pasta_exemplos / "documents").glob("automation-manifest--*.json"))
    assert exemplos
    for exemplo in exemplos:
        documento = json.loads(exemplo.read_text(encoding="utf-8"))["documento"]
        pasta = tmp_path / exemplo.stem
        pasta.mkdir()
        (pasta / "automation.yaml").write_text(yaml.safe_dump(documento, allow_unicode=True), encoding="utf-8")
        lido = ler(pasta)
        achados = list(contrato(lido, ler_codigo(lido)))
        assert bool(achados) == (pasta_exemplos == "invalid"), (exemplo.name, [a.mensagem for a in achados])


# -- entrada e Python ----------------------------------------------------------------------------------------------

def test_modulo_de_entrada_que_nao_existe_e_erro(tmp_path: Path) -> None:
    resultado = validar(com(tmp_path, {"automation.yaml": MANIFESTO.replace("exemplo.principal", "exemplo.outro")}))
    falta = achado(resultado, "ENTRADA_NAO_ENCONTRADA")
    assert falta.gravidade == ERRO and falta.linha == MANIFESTO.splitlines().index("  module: exemplo.principal") + 1


def test_codigo_em_src_e_aviso_do_modo_agente(tmp_path: Path) -> None:
    pasta = com(tmp_path, {"exemplo/__init__.py": None, "exemplo/principal.py": None,
                           "src/exemplo/__init__.py": "", "src/exemplo/principal.py": PRINCIPAL})
    resultado = validar(pasta)
    assert "LAYOUT_SRC" in codigos(resultado) and "ENTRADA_NAO_ENCONTRADA" not in codigos(resultado)


def test_funcao_de_entrada_que_nao_existe_e_erro(tmp_path: Path) -> None:
    texto = MANIFESTO.replace("type: python-module", "type: python-function").replace(
        "  module: exemplo.principal\n", "  module: exemplo.principal\n  function: rodar\n")
    assert "FUNCAO_NAO_ENCONTRADA" in codigos(validar(com(tmp_path, {"automation.yaml": texto})))
    assert "FUNCAO_NAO_ENCONTRADA" not in codigos(validar(com(tmp_path, {"automation.yaml": texto.replace("rodar", "main")})))


def test_python_version_ausente_ou_divergente(tmp_path: Path) -> None:
    assert achado(validar(com(tmp_path, {".python-version": None})), "PYTHON_VERSION_AUSENTE").corrigivel
    assert "PYTHON_VERSION_DIVERGENTE" in codigos(validar(com(tmp_path, {".python-version": "3.11\n"})))


def test_versao_do_python_sem_aspas_vira_outro_numero(tmp_path: Path) -> None:
    texto = MANIFESTO.replace("version: '3.12'", "version: 3.10")
    resultado = validar(com(tmp_path, {"automation.yaml": texto, ".python-version": "3.10\n"}))
    assert "RUNTIME_VERSAO_SEM_ASPAS" in codigos(resultado)


# -- SDK, comunicação, etapas ----------------------------------------------------------------------------------------

def test_codigo_sem_sdk_e_erro(tmp_path: Path) -> None:
    resultado = validar(com(tmp_path, {"exemplo/principal.py": "print('oi')\n"}))
    assert achado(resultado, "SDK_NAO_USADO").gravidade == ERRO


def test_sdk_sem_minimo_sem_dependencia_ou_sem_versao(tmp_path: Path) -> None:
    sem_minimo = MANIFESTO.replace(f"sdk:\n  minimo: {VERSAO_SDK}\n", "")
    assert achado(validar(com(tmp_path, {"automation.yaml": sem_minimo})), "SDK_SEM_VERSAO_MINIMA").corrigivel
    sem_dependencia = PYPROJECT.replace(f'    "portal-automacoes-sdk>={VERSAO_SDK}",\n', "")
    assert "SDK_FORA_DAS_DEPENDENCIAS" in codigos(validar(com(tmp_path, {"pyproject.toml": sem_dependencia})))
    do_github = PYPROJECT.replace(f">={VERSAO_SDK}", " @ git+https://github.com/exemplo/sdk@master")
    assert "SDK_SEM_VERSAO" in codigos(validar(com(tmp_path, {"pyproject.toml": do_github})))
    pede_mais = MANIFESTO.replace(f"minimo: {VERSAO_SDK}", "minimo: 99.0.0")
    assert achado(validar(com(tmp_path, {"automation.yaml": pede_mais})), "SDK_DESATUALIZADO").gravidade == ERRO


def test_falar_com_o_portal_por_fora_do_sdk_e_erro(tmp_path: Path) -> None:
    codigo = PRINCIPAL + "\nimport os\nURL = '/api/v1/direto/jobs'\nTOKEN = os.environ['PORTAL_JOB_TOKEN']\n"
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo}))
    assert [a.gravidade for a in resultado.achados if a.codigo == "COMUNICACAO_FORA_DO_SDK"] == [ERRO, ERRO]


def test_etapa_usada_e_nao_declarada_aponta_o_arquivo_e_a_linha(tmp_path: Path) -> None:
    codigo = PRINCIPAL.replace('            if a.deve_parar():', '            a.iniciar_etapa("conferir")\n'
                                                                    '            if a.deve_parar():')
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo}))
    etapa = achado(resultado, "ETAPA_NAO_DECLARADA")
    assert etapa.arquivo == "exemplo/principal.py" and etapa.linha == 7 and "'conferir'" in etapa.mensagem


def test_etapa_declarada_sem_uso_so_quando_todas_as_chaves_sao_fixas(tmp_path: Path) -> None:
    texto = MANIFESTO.replace("- chave: ler\n  nome: Ler\n", "- chave: ler\n  nome: Ler\n- chave: gravar\n")
    assert "ETAPA_SEM_USO" in codigos(validar(com(tmp_path, {"automation.yaml": texto})))
    calculada = PRINCIPAL.replace('            if a.deve_parar():', '            a.iniciar_etapa(nome)\n'
                                                                       '            if a.deve_parar():')
    resultado = validar(com(tmp_path, {"automation.yaml": texto, "exemplo/principal.py": calculada}))
    assert "ETAPA_SEM_USO" not in codigos(resultado)


def test_sem_parada_e_sem_tempo_limite_sao_avisos(tmp_path: Path) -> None:
    codigo = PRINCIPAL.replace("            if a.deve_parar():\n                return\n", "            pass\n")
    texto = MANIFESTO.replace("  timeout_seconds: 600\n", "")
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo, "automation.yaml": texto}))
    assert {"SEM_PARADA", "SEM_TEMPO_LIMITE"} <= codigos(resultado) and resultado.ok


def test_sem_testes_e_aviso(tmp_path: Path) -> None:
    assert "SEM_TESTES" in codigos(validar(com(tmp_path, {"tests/test_principal.py": None})))


# -- dependências --------------------------------------------------------------------------------------------------

def test_dependencias_nao_declaradas(tmp_path: Path) -> None:
    codigo = PRINCIPAL + textwrap.dedent("""
        import json
        import requests
        import win32ui
        from exemplo import principal
        try:
            import opcional_que_nao_existe
        except ImportError:
            opcional_que_nao_existe = None
    """)
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo}))
    faltam = {a.mensagem.split(" e ")[0] for a in resultado.achados if a.codigo == "DEPENDENCIA_NAO_DECLARADA"}
    assert faltam == {"o código importa requests", "o código importa win32ui"}
    assert "pywin32" in achado(resultado, "DEPENDENCIA_NAO_DECLARADA").mensagem or any(
        "pywin32" in a.mensagem for a in resultado.achados)
    declarado = PYPROJECT.replace('dependencies = [\n', 'dependencies = [\n    "requests>=2",\n    "pywin32",\n')
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo, "pyproject.toml": declarado}))
    assert "DEPENDENCIA_NAO_DECLARADA" not in codigos(resultado)


def test_sem_arquivo_de_dependencias_e_erro_quando_usa_biblioteca_de_fora(tmp_path: Path) -> None:
    codigo = PRINCIPAL + "\nimport requests\n"
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo, "pyproject.toml": None}))
    assert achado(resultado, "SEM_DEPENDENCIAS").gravidade == ERRO


def test_dependencia_so_no_pyproject_e_erro_quando_a_maquina_instala_pelo_requirements(tmp_path: Path) -> None:
    """A máquina monta o Python só pelo requirements.txt; o teste de prontidão confere também o pyproject.toml."""
    pyproject = PYPROJECT.replace("dependencies = [\n", "dependencies = [\n    \"openadapt[capture]>=1.19,<2\",\n"
                                  "    \"pywin32>=306\",\n    \"colorama; sys_platform == 'linux'\",\n")
    requisitos = f"portal-automacoes-sdk=={VERSAO_SDK}\npywin32==312\n"
    resultado = validar(com(tmp_path, {"pyproject.toml": pyproject, "requirements.txt": requisitos}))
    fora = [a for a in resultado.achados if a.codigo == "DEPENDENCIA_FORA_DO_REQUIREMENTS"]
    assert [(a.gravidade, a.arquivo, a.linha) for a in fora] == [(ERRO, "pyproject.toml", 6)]
    assert "openadapt" in fora[0].mensagem and "optional-dependencies" in (fora[0].sugestao or "")
    # Só no PC de desenvolvimento: em [project.optional-dependencies] não chega à máquina nem ao teste.
    opcional = PYPROJECT + '\n[project.optional-dependencies]\ngravacao = ["openadapt[capture]>=1.19,<2"]\n'
    resultado = validar(com(tmp_path, {"pyproject.toml": opcional, "requirements.txt": requisitos}))
    assert "DEPENDENCIA_FORA_DO_REQUIREMENTS" not in codigos(resultado)
    # Sem requirements.txt, o pyproject.toml é o que se instala: nada a comparar.
    resultado = validar(com(tmp_path, {"pyproject.toml": pyproject, "requirements.txt": None}))
    assert "DEPENDENCIA_FORA_DO_REQUIREMENTS" not in codigos(resultado)


def test_import_que_nao_compila_e_erro(tmp_path: Path) -> None:
    resultado = validar(com(tmp_path, {"exemplo/quebrado.py": "def x(:\n"}))
    assert achado(resultado, "ARQUIVO_NAO_COMPILA").arquivo == "exemplo/quebrado.py"


# -- segredos, caminhos, endereços --------------------------------------------------------------------------------

def test_segredo_no_codigo_e_erro_e_a_mensagem_nao_mostra_o_valor(tmp_path: Path) -> None:
    codigo = PRINCIPAL + '\nSENHA = "minhaSenhaForte123"\nACESSO = {"senha": "DOMINIO_DB_PASSWORD"}\n'
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo}))
    segredos = [a for a in resultado.achados if a.codigo == "SEGREDO_NO_CODIGO"]
    assert len(segredos) == 1 and segredos[0].gravidade == ERRO and segredos[0].linha == 14
    assert "minhaSenhaForte123" not in json.dumps(resultado.como_dict())


def test_em_teste_so_vale_token_de_formato_conhecido(tmp_path: Path) -> None:
    teste = 'def test_x():\n    chamar(token="segredo", senha="errada123")\n'
    assert "SEGREDO_NO_CODIGO" not in codigos(validar(com(tmp_path, {"tests/test_principal.py": teste})))
    vazado = teste + 'TOKEN = "ghp_' + "a" * 36 + '"\n'
    assert "SEGREDO_NO_CODIGO" in codigos(validar(com(tmp_path, {"tests/test_principal.py": vazado})))


def test_credencial_em_variavel_de_ambiente_e_aviso(tmp_path: Path) -> None:
    codigo = PRINCIPAL + "\nimport os\nSENHA = os.getenv('DOMINIO_SENHA')\nMODO = os.environ.get('PORTAL_MODO')\n"
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo}))
    assert "CREDENCIAL_EM_VARIAVEL" in codigos(resultado) and "VARIAVEL_DO_PORTAL" in codigos(resultado)


def test_caminho_e_endereco_fixos_menos_em_texto_de_exemplo(tmp_path: Path) -> None:
    codigo = PRINCIPAL + textwrap.dedent(r'''
        SAIDA = "C:\\dados\\saida"
        PROGRAMA = r"C:\Contabil\contabil.exe"
        AJUDA = "pasta, ex.: F:\\exemplo"
        PORTAL = "http://192.168.1.10:8000"
        SITE = "https://www.gov.br/receita"
    ''')
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo}))
    caminhos = [a for a in resultado.achados if a.codigo == "CAMINHO_ABSOLUTO"]
    assert [a.linha for a in caminhos] == [14, 15]
    assert "requisitos.programas" in caminhos[1].sugestao
    assert [a.linha for a in resultado.achados if a.codigo == "ENDERECO_FIXO"] == [17]


# -- correções ----------------------------------------------------------------------------------------------------

def test_corrigir_cria_o_python_version_e_acrescenta_sdk_e_etapas_mantendo_o_resto(tmp_path: Path) -> None:
    texto = MANIFESTO.replace("etapas:\n- chave: ler\n  nome: Ler\n", "").replace(f"sdk:\n  minimo: {VERSAO_SDK}\n", "")
    texto = texto.replace("\n", "\r\n")
    pasta = com(tmp_path, {".python-version": None})
    (pasta / "automation.yaml").write_bytes(texto.encode("utf-8"))
    antes = validar(pasta)
    assert {"PYTHON_VERSION_AUSENTE", "SDK_SEM_VERSAO_MINIMA", "ETAPAS_NAO_DECLARADAS"} <= codigos(antes)

    depois = validar(pasta, corrigir=True)
    assert len(depois.corrigidos) == 3, depois.corrigidos
    assert depois.achados == [], [a.como_dict() for a in depois.achados]
    exata = f"3.12.{sys.version_info.micro}" if sys.version_info[:2] == (3, 12) else "3.12"
    assert (pasta / ".python-version").read_text(encoding="utf-8") == exata + "\n"
    gravado = (pasta / "automation.yaml").read_bytes().decode("utf-8")
    assert gravado.startswith(texto) and "\n" not in gravado.replace("\r\n", "")
    assert "# Manifesto de teste" in gravado
    dados = yaml.safe_load(gravado)
    assert dados["sdk"] == {"minimo": VERSAO_SDK} and dados["etapas"] == [{"chave": "ler", "nome": "Ler"}]

    de_novo = validar(pasta, corrigir=True)
    assert de_novo.corrigidos == [] and (pasta / "automation.yaml").read_bytes().decode("utf-8") == gravado


def test_corrigir_nao_mexe_em_bloco_que_ja_existe(tmp_path: Path) -> None:
    texto = MANIFESTO.replace(f"sdk:\n  minimo: {VERSAO_SDK}\n", "sdk: {}\n")
    pasta = com(tmp_path, {"automation.yaml": texto})
    resultado = validar(pasta, corrigir=True)
    assert resultado.corrigidos == [] and (pasta / "automation.yaml").read_text(encoding="utf-8") == texto
    assert not achado(resultado, "SDK_SEM_VERSAO_MINIMA").corrigivel


# -- comando ----------------------------------------------------------------------------------------------------

def test_comando_validar_sai_com_1_quando_ha_erro(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validar", str(projeto(tmp_path / "bom"))]) == 0
    assert "Tudo no padrão" in capsys.readouterr().out
    ruim = com(tmp_path / "ruim", {"exemplo/principal.py": "print('oi')\n"})
    assert main(["validar", str(ruim), "--json"]) == 1
    saida = json.loads(capsys.readouterr().out)
    assert saida["ok"] is False and saida["erros"] == 1 and saida["achados"][0]["codigo"] == "SDK_NAO_USADO"


def test_comando_validar_com_pasta_que_nao_existe(tmp_path: Path) -> None:
    assert main(["validar", str(tmp_path / "nao-existe")]) == 2


# -- contrato 1.2: prontidão, segredos, configuração e programas ----------------------------------------------------

def test_sem_teste_de_prontidao_e_erro_no_12_e_aviso_nas_antigas(tmp_path: Path) -> None:
    sem_testes = MANIFESTO.split("testes:\n")[0]
    no_12 = validar(com(tmp_path / "a", {"automation.yaml": sem_testes}))
    assert achado(no_12, "SEM_TESTE_DE_PRONTIDAO").gravidade == ERRO
    no_11 = validar(com(tmp_path / "b", {"automation.yaml": sem_testes.replace("'1.2'", "'1.1'")}))
    assert achado(no_11, "SEM_TESTE_DE_PRONTIDAO").gravidade == "aviso" and no_11.ok
    # Modo direto: o Agent não instala, então não cobra.
    direto = sem_testes.replace("type: python-module\n  module: exemplo.principal", "type: externa")
    assert "SEM_TESTE_DE_PRONTIDAO" not in codigos(validar(com(tmp_path / "c", {"automation.yaml": direto})))


def test_teste_de_prontidao_que_nao_existe(tmp_path: Path) -> None:
    texto = MANIFESTO.replace("exemplo.prontidao:pasta", "exemplo.prontidao:outra")
    resultado = validar(com(tmp_path, {"automation.yaml": texto}))
    erro = achado(resultado, "TESTE_DE_PRONTIDAO_NAO_ENCONTRADO")
    assert "exemplo.prontidao não define outra" in erro.mensagem and erro.linha is not None
    sem_modulo = validar(com(tmp_path / "b", {"automation.yaml": MANIFESTO.replace("exemplo.prontidao:", "exemplo.nada:")}))
    assert "o módulo exemplo.nada não existe" in achado(sem_modulo, "TESTE_DE_PRONTIDAO_NAO_ENCONTRADO").mensagem


@pytest.mark.parametrize("corpo, trecho", [
    ("    return True\n", "não chama t.conferir"),
    ("    pass\n", "não chama t.conferir"),
    ("    t.conferir(True, 'ok')\n", "valor fixo (True)"),
])
def test_teste_de_prontidao_que_nao_confere_nada(tmp_path: Path, corpo: str, trecho: str) -> None:
    resultado = validar(com(tmp_path, {"exemplo/prontidao.py": "def pasta(t):\n" + corpo}))
    erro = achado(resultado, "TESTE_SEM_CONFERENCIA")
    assert trecho in erro.mensagem and erro.arquivo == "exemplo/prontidao.py" and erro.linha == 1
    assert not resultado.ok


def test_teste_que_so_diz_nao_verificavel_passa_no_validador(tmp_path: Path) -> None:
    corpo = "def pasta(t):\n    t.nao_verificavel('só com a pessoa na máquina')\n"
    assert "TESTE_SEM_CONFERENCIA" not in codigos(validar(com(tmp_path, {"exemplo/prontidao.py": corpo})))


def test_teste_de_prontidao_repetido(tmp_path: Path) -> None:
    texto = MANIFESTO + "  - chave: pasta\n    nome: De novo\n    funcao: exemplo.prontidao:pasta\n"
    assert achado(validar(com(tmp_path, {"automation.yaml": texto})), "TESTE_DE_PRONTIDAO_REPETIDO").gravidade == ERRO


def test_segredo_lido_e_nao_declarado(tmp_path: Path) -> None:
    principal = PRINCIPAL.replace('        with a.etapa("ler"):', '        a.segredo("dominio", "senha")\n'
                                                                      '        with a.etapa("ler"):')
    resultado = validar(com(tmp_path, {"exemplo/principal.py": principal}))
    erro = achado(resultado, "SEGREDO_NAO_DECLARADO")
    assert erro.gravidade == ERRO and erro.arquivo == "exemplo/principal.py" and "'dominio'" in erro.mensagem
    declarado = MANIFESTO + "segredos:\n- chave: dominio\n  campos: [usuario, senha]\n- chave: smtp\n"
    resultado = validar(com(tmp_path / "b", {"exemplo/principal.py": principal, "automation.yaml": declarado}))
    assert "SEGREDO_NAO_DECLARADO" not in codigos(resultado)
    assert "'smtp'" in achado(resultado, "SEGREDO_SEM_USO").mensagem


def test_segredo_nao_declarado_e_so_aviso_na_11(tmp_path: Path) -> None:
    principal = PRINCIPAL.replace('        with a.etapa("ler"):', '        a.segredo("dominio")\n        with a.etapa("ler"):')
    antigo = MANIFESTO.replace("'1.2'", "'1.1'")
    sem_lista = validar(com(tmp_path, {"exemplo/principal.py": principal, "automation.yaml": antigo}))
    assert "SEGREDO_NAO_DECLARADO" not in codigos(sem_lista)  # 1.1 sem segredos: nada a comparar
    com_lista = validar(com(tmp_path / "b", {"exemplo/principal.py": principal,
                                             "automation.yaml": antigo + "segredos:\n- chave: smtp\n"}))
    assert achado(com_lista, "SEGREDO_NAO_DECLARADO").gravidade == "aviso"


def test_configuracao_lida_e_nao_declarada(tmp_path: Path) -> None:
    prontidao = "def pasta(t):\n    t.conferir(t.config('pasta_dominio'), 'a pasta configurada')\n"
    resultado = validar(com(tmp_path, {"exemplo/prontidao.py": prontidao}))
    assert achado(resultado, "CONFIGURACAO_NAO_DECLARADA").arquivo == "exemplo/prontidao.py"
    declarada = MANIFESTO + "configuracao:\n- chave: pasta_dominio\n  rotulo: Pasta da Domínio\n  tipo: pasta\n"
    resultado = validar(com(tmp_path / "b", {"exemplo/prontidao.py": prontidao, "automation.yaml": declarada}))
    assert "CONFIGURACAO_NAO_DECLARADA" not in codigos(resultado) and resultado.ok


def test_programas_com_versao_e_repetidos(tmp_path: Path) -> None:
    ok = MANIFESTO + "requisitos:\n  programas:\n  - dominio-folha\n  - {id: excel, versao: '>=16,<17', obrigatorio: false}\n" \
                     "  acessos: ['https://www.gov.br', 'db.intranet:2638']\n"
    assert validar(com(tmp_path / "a", {"automation.yaml": ok})).ok
    repetido = MANIFESTO + "requisitos:\n  programas: [excel, {id: excel, versao: '>=16'}]\n"
    assert achado(validar(com(tmp_path / "b", {"automation.yaml": repetido})), "PROGRAMA_REPETIDO").gravidade == ERRO
    errado = MANIFESTO + "requisitos:\n  programas: [{id: excel, versao: '16 ou mais'}]\n  acessos: ['ftp://x']\n"
    mensagens = [a.mensagem for a in validar(com(tmp_path / "c", {"automation.yaml": errado})).achados if a.codigo == "CONTRATO"]
    assert any("requisitos.programas.0" in m for m in mensagens) and any("requisitos.acessos.0" in m for m in mensagens)


def test_manifesto_duplicado_diz_onde_o_codigo_le_o_antigo(tmp_path: Path) -> None:
    leitor = "from pathlib import Path\n\nMANIFESTO = Path(__file__).parents[1] / 'portal' / 'automacao.json'\n"
    resultado = validar(com(tmp_path, {"portal/automacao.json": "{}", "exemplo/central.py": leitor}))
    sugestao = achado(resultado, "MANIFESTO_DUPLICADO").sugestao
    assert "o código lê o portal/automacao.json (exemplo/central.py:3)" in sugestao and "só depois apague" in sugestao
    sem_leitor = validar(com(tmp_path / "b", {"portal/automacao.json": "{}"}))
    assert achado(sem_leitor, "MANIFESTO_DUPLICADO").sugestao.endswith("apague o portal/automacao.json")


def test_janelas_sem_itens_juntos_avisa(tmp_path: Path) -> None:
    """Sem ``juntos: true`` o Portal manda um job por item, e as janelas nunca teriam dois para tratar juntos."""
    codigo = PRINCIPAL.replace('            if a.deve_parar():', '            a.rodar_lote(print, janelas=3)\n'
                                                                    '            if a.deve_parar():')
    itens = "itens:\n  nome: Empresa\n  chave: codigo\n"
    assert "\nitens:" not in MANIFESTO
    manifesto = MANIFESTO + itens
    aviso = achado(validar(com(tmp_path, {"exemplo/principal.py": codigo, "automation.yaml": manifesto})), "JANELAS_SEM_ITENS_JUNTOS")
    assert aviso.linha == 7 and "juntos: true" in aviso.sugestao
    uma_so = codigo.replace(", janelas=3", "")
    assert "JANELAS_SEM_ITENS_JUNTOS" not in codigos(validar(com(tmp_path, {"exemplo/principal.py": uma_so, "automation.yaml": manifesto})))
    manifesto += "  juntos: true\n"
    resultado = validar(com(tmp_path, {"exemplo/principal.py": codigo, "automation.yaml": manifesto}))
    assert "JANELAS_SEM_ITENS_JUNTOS" not in codigos(resultado) and "CONTRATO" not in codigos(resultado)
