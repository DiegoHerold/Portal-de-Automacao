"""As regras do padrão de automação, conferidas no projeto já lido (``projeto.ler`` e ``projeto.ler_codigo``).

Cada regra devolve achados; nenhuma altera arquivos (quem corrige é ``correcoes``). Os códigos são estáveis: a skill,
o Portal e os testes se referem a eles.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, Callable, Iterable

from .._versao import VERSAO as VERSAO_SDK
from ..manifesto import ManifestoInvalido, comando_do_manifesto
from .achado import AVISO, ERRO, Achado
from .projeto import (_NOME_DA_DEPENDENCIA, MANIFESTO, MANIFESTOS_ANTIGOS, NOME_DO_SDK, Chamada, LeituraDoCodigo,
                      Projeto, _toml, arquivos_de_texto, normalizar)

MAXIMO_POR_CODIGO = 10  # passou disso, um achado só diz quantos mais há
CHAMADAS_DE_ETAPA = {"etapa", "iniciar_etapa", "concluir_etapa"}
CHAMADAS_DE_ITEM = {"iniciar_item", "concluir_item", "item_ignorado", "rodar_lote"}
CHAMADAS_DE_PARADA = {"deve_parar", "verificar_parada", "cancelamento_pedido", "ao_cancelar", "ao_parar", "rodar_lote",
                      "dormir"}
# Nome do import -> nome da distribuição, quando diferem (o resto se acha pelo próprio nome ou pelo ambiente).
DISTRIBUICOES = {
    "yaml": "pyyaml", "PIL": "pillow", "cv2": "opencv-python", "bs4": "beautifulsoup4", "dateutil": "python-dateutil",
    "dotenv": "python-dotenv", "sklearn": "scikit-learn", "jwt": "pyjwt", "Crypto": "pycryptodome",
    "OpenSSL": "pyopenssl", "fitz": "pymupdf", "docx": "python-docx", "pptx": "python-pptx", "serial": "pyserial",
    "attr": "attrs", "win32api": "pywin32", "win32con": "pywin32", "win32gui": "pywin32", "win32com": "pywin32",
    "win32process": "pywin32", "win32clipboard": "pywin32", "win32event": "pywin32", "pywintypes": "pywin32",
    "pythoncom": "pywin32", "pkg_resources": "setuptools", "_pytest": "pytest", "playwright": "playwright",
    "portal_automacoes": NOME_DO_SDK,
}
_SEGREDO_ATRIBUIDO = re.compile(
    r"""(?ix)\b(senha|password|passwd|pwd|secret|segredo|token|api[_-]?key|client[_-]?secret|access[_-]?key)\w*"""
    r"""\s*["']?\s*[:=]\s*[rbuf]?["']([^"'\s]{6,})["']""")
_SEGREDO_CONHECIDO = re.compile(
    r"(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|gho_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}"
    r"|-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----|sk-[A-Za-z0-9]{32,})")
_PARECE_EXEMPLO = re.compile(r"(?i:^(x+|\*+|\.+|changeme|troque\w*|sua_?\w*|seu_?\w*|exemplo\w*|example\w*|dummy\w*|"
                             r"fake\w*|teste?\w*|placeholder|none|null|true|false)$)|[<>{}$%]"
                             r"|^[A-Z][A-Z0-9]*_[A-Z0-9_]+$")  # NOME_DE_VARIAVEL de ambiente, não o valor
_VARIAVEL_SENSIVEL = re.compile(r"(?i)(senha|password|passwd|pwd|secret|segredo|token|api_?key|apikey|credencia)")
_CAMINHO_ABSOLUTO = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/])[^\n]*$")
_ENDERECO_FIXO = re.compile(r"(?i)\bhttps?://(localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|"
                            r"172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|[\w.-]*intranet[\w.-]*)(:\d+)?")
_VERSAO_PYTHON = re.compile(r"^3\.\d{1,2}$")
_EXEMPLO = re.compile(r"(?i)(\bex\.|exemplo|\be\.g\.|example)")  # texto de ajuda, não um valor usado
VARIAVEIS_DO_SDK = {"PORTAL_URL", "PORTAL_JOB_ID", "PORTAL_JOB_ARQUIVO", "PORTAL_MODO", "PORTAL_SEGREDOS"}


def conferir(projeto: Projeto, codigo: LeituraDoCodigo) -> list[Achado]:
    achados: list[Achado] = []
    for regra in REGRAS:
        achados.extend(regra(projeto, codigo))
    return achados


# -- o manifesto ------------------------------------------------------------------------------------------------

def manifesto(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    if projeto.texto_do_manifesto is None and projeto.erro_de_leitura is None:
        antigo = next((n for n in MANIFESTOS_ANTIGOS if (projeto.pasta / n).is_file()), None)
        yield Achado("MANIFESTO_AUSENTE", ERRO, f"falta o {MANIFESTO}, o manifesto que o Portal e o Agent leem",
                     sugestao=(f"converta o {antigo} para o {MANIFESTO} (contrato 1.2)" if antigo else
                               "crie com 'portal-automacoes nova' ou copie o modelo do guia do contrato"))
        return
    if projeto.erro_de_leitura is not None:
        mensagem, linha = projeto.erro_de_leitura
        yield Achado("MANIFESTO_ILEGIVEL", ERRO, mensagem, MANIFESTO, linha)
        return
    for nome in MANIFESTOS_ANTIGOS:
        if (projeto.pasta / nome).is_file():
            # O código ainda lê o antigo? Apagar quebraria a automação: primeiro o código passa a ler o automation.yaml.
            leitores = sorted({f"{projeto.relativo(a)}:{l}" for a, l, texto in codigo.textos
                               if Path(nome).name in texto and codigo_da_automacao(a, projeto)})
            if leitores:
                mais = f" e em mais {len(leitores) - 1} lugar(es)" if len(leitores) > 1 else ""
                sugestao = (f"o código lê o {nome} ({leitores[0]}{mais}): passe a ler o {MANIFESTO} "
                            f"(portal_automacoes.manifesto.ler_manifesto) e só depois apague o {nome}")
            else:
                sugestao = f"deixe só o {MANIFESTO} (ele serve aos dois modos) e apague o {nome}"
            yield Achado("MANIFESTO_DUPLICADO", AVISO,
                         f"há dois manifestos: {nome} e {MANIFESTO}; um muda e o outro fica para trás", nome,
                         sugestao=sugestao)


@lru_cache(maxsize=1)
def _validador_do_contrato() -> Any:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    pasta = resources.files("portal_automacoes").joinpath("contrato")
    esquemas = [json.loads(pasta.joinpath(n).read_text(encoding="utf-8"))
                for n in ("automation-manifest.schema.json", "capability-requirement.schema.json")]
    registro = Registry().with_resources((e["$id"], Resource.from_contents(e)) for e in esquemas)
    return Draft202012Validator(esquemas[0], registry=registro)


def contrato(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    if projeto.manifesto is None:
        return
    erros = sorted(_validador_do_contrato().iter_errors(projeto.manifesto), key=lambda e: [str(p) for p in e.absolute_path])
    for erro in erros:
        caminho = tuple(erro.absolute_path)
        campo = ".".join(str(p) for p in caminho) or "(raiz)"
        yield Achado("CONTRATO", ERRO, f"{campo}: {_mensagem_do_contrato(erro)}", MANIFESTO, projeto.linha(*caminho),
                     sugestao="o guia do contrato (contracts/manifests/README.md) mostra cada campo com exemplo")


def _mensagem_do_contrato(erro: Any) -> str:
    valor, regra, esperado = erro.instance, erro.validator, erro.validator_value
    if regra == "required":
        faltam = [c for c in esperado if not isinstance(valor, dict) or c not in valor]
        return "falta " + ", ".join(faltam)
    if regra == "anyOf" and not erro.absolute_path:
        return "falta a identidade: o bloco automation com id, name e version"
    if regra == "anyOf" and list(erro.absolute_path) == ["execution"]:
        return "falta o mode (tela, navegador ou segundo_plano)"
    if regra in ("anyOf", "oneOf") and erro.context:
        from jsonschema.exceptions import best_match

        return _mensagem_do_contrato(best_match(erro.context))
    if regra == "enum":
        return f"{valor!r} não vale; use um destes: {', '.join(map(str, esperado))}"
    if regra == "pattern":
        return f"{valor!r} fora do formato esperado"
    if regra == "type":
        nomes = {"string": "texto", "integer": "número inteiro", "number": "número", "boolean": "true ou false",
                 "object": "um bloco (campo: valor)", "array": "uma lista"}
        tipos = esperado if isinstance(esperado, list) else [esperado]
        return "precisa ser " + " ou ".join(nomes.get(t, t) for t in tipos)
    if regra == "additionalProperties":
        return "campo não previsto aqui: " + ", ".join(sorted(set(valor) - set(erro.schema.get("properties", {}))))
    if regra == "uniqueItems":
        return "há itens repetidos"
    if regra in ("minItems", "maxItems"):
        return f"a lista precisa ter {'pelo menos' if regra == 'minItems' else 'no máximo'} {esperado} item(ns)"
    if regra in ("minimum", "maximum"):
        return f"{valor} {'abaixo do mínimo' if regra == 'minimum' else 'acima do máximo'} ({esperado})"
    if regra == "not":
        return f"{valor!r} não é aceito aqui"
    return erro.message


# -- como inicia ------------------------------------------------------------------------------------------------

def entrada(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    if projeto.manifesto is None:
        return
    tipo, dados = projeto.tipo_de_entrada, projeto.entrada
    if tipo in ("python-module", "python-function") and isinstance(dados.get("module"), str):
        modulo = dados["module"]
        achado = _achar_modulo(projeto.pasta, modulo)
        if achado is None:
            yield Achado("ENTRADA_NAO_ENCONTRADA", ERRO, f"o módulo {modulo} (entrypoint.module) não existe no projeto",
                         MANIFESTO, projeto.linha("entrypoint", "module"),
                         sugestao="confira o nome: pacote/arquivo.py a partir da raiz (sem src.)")
            return
        arquivo, base = achado
        if base == "src":
            yield Achado("LAYOUT_SRC", AVISO, f"{modulo} está em src/: no modo agente, o Agent só procura o código na raiz "
                         "do pacote e em application/", projeto.relativo(arquivo),
                         sugestao="mova o pacote de src/ para a raiz do projeto (ou deixe o empacotar gerar a wheel)")
        if tipo == "python-function":
            funcao = dados.get("function") or dados.get("callable")
            if isinstance(funcao, str) and not _define(arquivo, funcao):
                yield Achado("FUNCAO_NAO_ENCONTRADA", ERRO, f"{modulo} não define {funcao} (entrypoint.function)",
                             projeto.relativo(arquivo), sugestao=f"crie def {funcao}() no módulo ou corrija o nome")
    elif tipo in ("powershell-script", "executable") and isinstance(dados.get("path"), str):
        if not (projeto.pasta / dados["path"]).is_file():
            yield Achado("ENTRADA_NAO_ENCONTRADA", ERRO, f"{dados['path']} (entrypoint.path) não existe no projeto",
                         MANIFESTO, projeto.linha("entrypoint", "path"))
    try:
        comando_do_manifesto(projeto.manifesto)
    except ManifestoInvalido as exc:
        if tipo:  # sem entrypoint o contrato já reclamou
            yield Achado("SEM_COMANDO_DIRETO", AVISO, f"no modo direto não há como iniciar: {exc}", MANIFESTO,
                         projeto.linha("entrypoint"), sugestao="acrescente direto: {comando: \"python -m ...\"}")


def _achar_modulo(pasta: Path, modulo: str) -> tuple[Path, str] | None:
    partes = modulo.split(".")
    for base in ("", "application", "src"):
        raiz = pasta / base if base else pasta
        caminho = raiz.joinpath(*partes)
        for candidato in (caminho.with_suffix(".py"), caminho / "__main__.py", caminho / "__init__.py"):
            if candidato.is_file():
                return candidato, base
    return None


def _define(arquivo: Path, nome: str) -> bool:
    try:
        arvore = ast.parse(arquivo.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return True  # quem não compila vira outro achado
    for no in arvore.body:
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and no.name == nome:
            return True
        if isinstance(no, (ast.Import, ast.ImportFrom)) and any((a.asname or a.name) == nome for a in no.names):
            return True
        if isinstance(no, ast.Assign) and any(isinstance(t, ast.Name) and t.id == nome for t in no.targets):
            return True
    return False


# -- Python e SDK ------------------------------------------------------------------------------------------------

def python(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    if not projeto.usa_python:
        return
    arquivo = projeto.pasta / ".python-version"
    runtime = (projeto.manifesto or {}).get("runtime")
    pedida = str(runtime.get("version")) if isinstance(runtime, dict) and runtime.get("version") is not None else None
    if isinstance(runtime, dict) and isinstance(runtime.get("version"), float):
        yield Achado("RUNTIME_VERSAO_SEM_ASPAS", AVISO, f"runtime.version sem aspas: o YAML lê como o número {pedida} "
                     "(3.10 vira 3.1)", MANIFESTO, projeto.linha("runtime", "version"),
                     sugestao="escreva a versão entre aspas, ex.: version: '3.12'")
    if not arquivo.is_file():
        yield Achado("PYTHON_VERSION_AUSENTE", AVISO, "falta o .python-version: é ele que diz ao Agent qual Python usar",
                     ".python-version", sugestao=f"crie o arquivo com {pedida or _python_atual()}", corrigivel=True)
        return
    versao = arquivo.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0:1]
    versao_lida = versao[0].strip() if versao else ""
    curta = ".".join(versao_lida.split(".")[:2])
    if not _VERSAO_PYTHON.match(curta):
        yield Achado("PYTHON_VERSION_INVALIDA", ERRO, f"o .python-version diz {versao_lida!r}; use 3.N.M (ex.: 3.12.10)",
                     ".python-version", 1, sugestao="escreva a versão completa de um Python publicado no Portal")
        return
    if pedida and _VERSAO_PYTHON.match(pedida) and pedida != curta:
        yield Achado("PYTHON_VERSION_DIVERGENTE", AVISO, f"o .python-version diz {curta} e o runtime.version diz {pedida}",
                     MANIFESTO, projeto.linha("runtime", "version"), sugestao="deixe os dois iguais")
    if projeto.requires_python:
        try:
            from packaging.specifiers import InvalidSpecifier, SpecifierSet
        except ImportError:
            return
        try:
            aceita = f"{curta}.0" in SpecifierSet(projeto.requires_python)
        except InvalidSpecifier:
            return
        if not aceita:
            yield Achado("PYTHON_FORA_DO_REQUIRES", ERRO, f"o .python-version ({curta}) não atende o requires-python "
                         f"({projeto.requires_python}) do pyproject.toml", "pyproject.toml")


def _python_atual() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def _versao(texto: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", texto.split("-")[0].split("+")[0])[:3])


def codigo_da_automacao(caminho: Path, projeto: Projeto) -> bool:
    partes = Path(projeto.relativo(caminho)).parts
    return not (partes and partes[0] in ("tests", "test", "testes")) and not partes[-1].startswith(("test_", "conftest"))


def sdk(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    if not projeto.usa_python:
        return
    usos = [onde for onde in codigo.importacoes.get("portal_automacoes", []) if codigo_da_automacao(onde[0], projeto)]
    if not usos:
        yield Achado("SDK_NAO_USADO", ERRO, "o código não usa o SDK (portal_automacoes): o Portal não vê etapas, itens, "
                     "logs nem pedidos de parada", sugestao="from portal_automacoes import Automacao; "
                     "with Automacao.conectar() as a: ...")
        return
    bloco = (projeto.manifesto or {}).get("sdk")
    minimo = bloco.get("minimo") if isinstance(bloco, dict) else None
    if projeto.manifesto is not None and not minimo:
        yield Achado("SDK_SEM_VERSAO_MINIMA", AVISO, "o automation.yaml não diz a versão mínima do SDK", MANIFESTO,
                     sugestao=f"acrescente sdk: {{minimo: {VERSAO_SDK}}}", corrigivel="sdk" not in projeto.manifesto)
    elif isinstance(minimo, str) and _versao(minimo) > _versao(VERSAO_SDK):
        yield Achado("SDK_DESATUALIZADO", ERRO, f"a automação pede o SDK {minimo} e este é o {VERSAO_SDK}", MANIFESTO,
                     projeto.linha("sdk", "minimo"), sugestao="atualize o SDK nesta máquina")
    if projeto.onde_dependencias:
        if NOME_DO_SDK not in projeto.dependencias:
            yield Achado("SDK_FORA_DAS_DEPENDENCIAS", AVISO, f"o {NOME_DO_SDK} não está nas dependências", projeto.onde_dependencias,
                         sugestao=f'acrescente "{NOME_DO_SDK}>={minimo or VERSAO_SDK}" às dependências')
        elif not projeto.dependencias[NOME_DO_SDK]:
            yield Achado("SDK_SEM_VERSAO", AVISO, f"o {NOME_DO_SDK} está nas dependências sem versão (ou pelo endereço do "
                         "GitHub): cada máquina pode acabar com um SDK diferente", projeto.onde_dependencias,
                         sugestao=f'use "{NOME_DO_SDK}>={minimo or VERSAO_SDK}"')


def comunicacao(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    for arquivo, linha, texto in codigo.textos:
        if "/api/v1/" in texto and codigo_da_automacao(arquivo, projeto):
            yield Achado("COMUNICACAO_FORA_DO_SDK", ERRO, "o código chama a API do Portal direto; só o SDK fala com o Portal",
                         projeto.relativo(arquivo), linha, sugestao="use os métodos da Automacao (log, passo, item, etapa...)")
    for arquivo, linha, nome in codigo.ambiente:
        if not codigo_da_automacao(arquivo, projeto):
            continue
        if nome == "PORTAL_JOB_TOKEN":
            yield Achado("COMUNICACAO_FORA_DO_SDK", ERRO, "o código lê o PORTAL_JOB_TOKEN: só o SDK usa o token do job",
                         projeto.relativo(arquivo), linha, sugestao="use Automacao.conectar()")
        elif nome in VARIAVEIS_DO_SDK:
            yield Achado("VARIAVEL_DO_PORTAL", AVISO, f"o código lê {nome}, que é do SDK", projeto.relativo(arquivo), linha,
                         sugestao="use job_atual() para os parâmetros e itens, e Automacao.conectar() para o resto")


# -- etapas, itens e parada -----------------------------------------------------------------------------------------

def etapas(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    if projeto.manifesto is None:
        return
    chamadas = [c for c in codigo.chamadas if c.nome in CHAMADAS_DE_ETAPA and codigo_da_automacao(c.arquivo, projeto)]
    usadas = [c for c in chamadas if c.primeiro_texto]
    declaradas = projeto.etapas_declaradas
    if not declaradas:
        if usadas:
            nomes = list(dict.fromkeys(c.primeiro_texto for c in usadas))
            yield Achado("ETAPAS_NAO_DECLARADAS", AVISO, f"o código usa as etapas {', '.join(nomes)} e o automation.yaml "
                         "não declara nenhuma: o Portal não mostra nome nem estimativa", MANIFESTO,
                         sugestao="declare em etapas: (chave e nome)", corrigivel="etapas" not in projeto.manifesto)
        return
    for chamada in usadas:
        if chamada.primeiro_texto not in declaradas:
            yield Achado("ETAPA_NAO_DECLARADA", AVISO, f"a etapa {chamada.primeiro_texto!r} não está em etapas: do "
                         "automation.yaml", projeto.relativo(chamada.arquivo), chamada.linha,
                         sugestao=f"declare a etapa ou use uma destas: {', '.join(declaradas)}")
    if usadas and len(usadas) == len(chamadas):  # com chave calculada no código não dá para saber o que sobra
        citadas = {c.primeiro_texto for c in usadas}
        for chave in declaradas:
            if chave not in citadas:
                yield Achado("ETAPA_SEM_USO", AVISO, f"a etapa {chave!r} está declarada e o código não a usa", MANIFESTO,
                             _linha_da_etapa(projeto, chave), sugestao="apague a declaração ou use a etapa no código")


def _linha_da_etapa(projeto: Projeto, chave: str) -> int | None:
    for indice, etapa in enumerate((projeto.manifesto or {}).get("etapas") or []):
        if isinstance(etapa, dict) and etapa.get("chave") == chave:
            return projeto.linha("etapas", indice)
    return None


def itens_e_parada(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    if projeto.manifesto is None or not codigo.importacoes.get("portal_automacoes"):
        return
    nomes = {c.nome for c in codigo.chamadas if codigo_da_automacao(c.arquivo, projeto)}
    if nomes & CHAMADAS_DE_ITEM and not isinstance(projeto.manifesto.get("itens"), dict):
        yield Achado("ITENS_NAO_DECLARADOS", AVISO, "o código trabalha por item e o automation.yaml não diz o que é um "
                     "item: o Portal não oferece a escolha dos itens", MANIFESTO,
                     sugestao="declare itens: {nome: Empresa, chave: codigo}")
    itens = projeto.manifesto.get("itens")
    if isinstance(itens, dict) and itens.get("juntos") is not True:
        com_janelas = next((c for c in codigo.chamadas if c.nome == "rodar_lote" and "janelas" in c.nomeados
                            and codigo_da_automacao(c.arquivo, projeto)), None)
        if com_janelas is not None:
            yield Achado("JANELAS_SEM_ITENS_JUNTOS", AVISO, "o código trata vários itens ao mesmo tempo (janelas), mas o "
                         "Portal manda um job por item (ou por grupo): cada execução da automação receberia um só",
                         projeto.relativo(com_janelas.arquivo), com_janelas.linha,
                         sugestao="declare juntos: true em itens: no automation.yaml")
    if not nomes & CHAMADAS_DE_PARADA:
        yield Achado("SEM_PARADA", AVISO, "o código não trata o pedido de parar nem o de cancelar: o SDK interrompe a "
                     "automação no meio do que ela estiver fazendo", sugestao="feche o que precisa em @a.ao_cancelar e "
                     "consulte a.deve_parar() entre os passos (ou use a.rodar_lote)")


def competencia(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    """O Portal mostra a competência de cada execução (Painel, Histórico, Arquivos) pelo parâmetro com ``competencia``
    no nome. Um mês/ano com outro nome fica fora dessas telas."""
    dados = projeto.manifesto or {}
    nome = "parametros" if "parametros" in dados else "parameters"
    campos = dados.get(nome)
    if not isinstance(campos, list):
        return
    chaves = [str(c.get("chave") or "") for c in campos if isinstance(c, dict)]
    if any("competencia" in chave.lower() for chave in chaves):
        return
    for indice, campo in enumerate(campos):
        if isinstance(campo, dict) and campo.get("tipo") == "mes_ano":
            yield Achado("COMPETENCIA_COM_OUTRO_NOME", AVISO, f"o parâmetro {campo.get('chave')!r} é um mês/ano, mas o "
                         "Portal só mostra a competência da execução (Painel, Histórico, Arquivos) quando a chave tem "
                         "'competencia'", MANIFESTO, projeto.linha(nome, indice),
                         sugestao="se ele é a competência, troque a chave para competencia (e o código que a lê)")
            return


def tempo_limite(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    execucao = (projeto.manifesto or {}).get("execution")
    if isinstance(execucao, dict) and "timeout_seconds" not in execucao:
        yield Achado("SEM_TEMPO_LIMITE", AVISO, "sem execution.timeout_seconds: uma execução travada fica rodando para sempre",
                     MANIFESTO, projeto.linha("execution"), sugestao="acrescente timeout_seconds com folga sobre o maior lote")


def testes(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    if projeto.usa_python and not any(a.name.startswith("test_") or a.name.endswith("_test.py") for a in projeto.arquivos_python):
        yield Achado("SEM_TESTES", AVISO, "o projeto não tem testes (tests/test_*.py)",
                     sugestao="o 'portal-automacoes nova' traz um teste que roda a automação sem o Portal")


def _contrato_12(projeto: Projeto) -> bool:
    """Quem declara schema_version 1.2 (ou mais nova) assume as regras mais exigentes (as automações 1.0 e 1.1 seguem
    com aviso)."""
    return projeto.versao_do_contrato >= (1, 2)


def _contrato_13(projeto: Projeto) -> bool:
    """1.3: ambiente e persistencia declarados; o que o código lê de variável e abre de banco precisa estar lá."""
    return projeto.versao_do_contrato >= (1, 3)


def prontidao(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    """Os testes de prontidão: o Agent os roda na máquina de destino; a versão só fica disponível se passarem."""
    if projeto.manifesto is None:
        return
    bloco = projeto.manifesto.get("testes")
    declarados = bloco.get("prontidao") if isinstance(bloco, dict) else None
    if not declarados:
        if projeto.tipo_de_entrada in TIPOS_INSTALADOS_PELO_AGENT:
            yield Achado("SEM_TESTE_DE_PRONTIDAO", ERRO if _contrato_12(projeto) else AVISO,
                         "nenhum teste de prontidão: o Agent instala, mas não tem como saber se esta máquina consegue "
                         "rodar a automação (programa, pastas, acessos, configuração)", MANIFESTO,
                         sugestao="declare em testes.prontidao (chave, nome, funcao modulo:funcao) e escreva a função com "
                                  "t.conferir; o 'portal-automacoes nova' traz um exemplo")
        return
    if not isinstance(declarados, list):
        return  # o contrato já reclamou
    vistas: set[str] = set()
    for indice, teste in enumerate(declarados):
        if not isinstance(teste, dict) or not isinstance(teste.get("funcao"), str) or ":" not in teste["funcao"]:
            continue
        chave = str(teste.get("chave"))
        if chave in vistas:
            yield Achado("TESTE_DE_PRONTIDAO_REPETIDO", ERRO, f"dois testes de prontidão com a chave {chave!r}", MANIFESTO,
                         projeto.linha("testes", "prontidao", indice, "chave"), sugestao="dê uma chave diferente a cada um")
        vistas.add(chave)
        modulo, _, nome = teste["funcao"].partition(":")
        achado = _achar_modulo(projeto.pasta, modulo)
        funcao = _funcao(achado[0], nome) if achado else None
        if funcao is None:
            onde = f"o módulo {modulo} não existe no projeto" if achado is None else f"{modulo} não define {nome}"
            yield Achado("TESTE_DE_PRONTIDAO_NAO_ENCONTRADO", ERRO, f"teste {chave!r}: {onde}", MANIFESTO,
                         projeto.linha("testes", "prontidao", indice, "funcao"),
                         sugestao=f"crie def {nome}(t) em {modulo} ou corrija testes.prontidao[{indice}].funcao")
            continue
        problema = _teste_sem_conferencia(funcao)
        if problema:
            yield Achado("TESTE_SEM_CONFERENCIA", ERRO, f"o teste {chave!r} ({teste['funcao']}) {problema}: um teste que "
                         "não confere nada passa sem olhar", projeto.relativo(achado[0]), funcao.lineno,
                         sugestao="confira algo real da máquina com t.conferir(condição, 'o esperado', o_obtido), ou "
                                  "t.nao_verificavel('motivo') quando não der para conferir sozinho")


TIPOS_INSTALADOS_PELO_AGENT = {"python-module", "python-function", "powershell-script", "executable"}


def _funcao(arquivo: Path, nome: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    try:
        arvore = ast.parse(arquivo.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return None
    return next((n for n in arvore.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == nome), None)


def _teste_sem_conferencia(funcao: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """O motivo, se o corpo da função não confere nada de verdade; ``None`` se confere."""
    confere = False
    for no in ast.walk(funcao):
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr in ("conferir", "nao_verificavel"):
            if no.func.attr == "conferir" and no.args and isinstance(no.args[0], ast.Constant):
                return f"confere um valor fixo ({no.args[0].value!r}), que dá sempre o mesmo resultado"
            confere = True
        elif isinstance(no, (ast.Assert, ast.Raise)):
            confere = True
    return None if confere else "não chama t.conferir nem t.nao_verificavel"


def segredos_declarados(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    """O que o código lê com a.segredo precisa estar em segredos: (1.2): é por ali que o Portal mostra o que falta ligar
    antes de instalar."""
    if projeto.manifesto is None:
        return
    declarados_bruto = projeto.manifesto.get("segredos")
    if declarados_bruto is None and not _contrato_12(projeto):
        return  # 1.0 e 1.1 sem a lista: nada a comparar
    declarados = {str(s.get("chave")) for s in declarados_bruto or [] if isinstance(s, dict) and s.get("chave")}
    chamadas = [c for c in codigo.chamadas if c.nome in ("segredo", "segredos") and codigo_da_automacao(c.arquivo, projeto)]
    usados: dict[str, Chamada] = {}
    for chamada in chamadas:
        if chamada.primeiro_texto:
            usados.setdefault(chamada.primeiro_texto.strip().lower().replace(" ", "_"), chamada)
    for chave, chamada in usados.items():
        if chave not in declarados:
            yield Achado("SEGREDO_NAO_DECLARADO", ERRO if _contrato_12(projeto) else AVISO,
                         f"o código lê o segredo {chave!r} e ele não está em segredos: do automation.yaml",
                         projeto.relativo(chamada.arquivo), chamada.linha,
                         sugestao=f"declare em segredos: - chave: {chave} (com os campos que a automação lê)")
    if chamadas and all(c.primeiro_texto for c in chamadas):  # com chave calculada no código não dá para saber
        for indice, segredo in enumerate(declarados_bruto or []):
            if isinstance(segredo, dict) and segredo.get("chave") and str(segredo["chave"]) not in usados:
                yield Achado("SEGREDO_SEM_USO", AVISO, f"o segredo {segredo['chave']!r} está declarado e o código não o lê",
                             MANIFESTO, projeto.linha("segredos", indice), sugestao="apague a declaração ou use o segredo")


def configuracao_declarada(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    """``a.config("x")`` e ``t.config("x")`` com x fora de configuracao: levantam KeyError ao rodar."""
    if projeto.manifesto is None or not codigo.importacoes.get("portal_automacoes"):
        return
    campos = projeto.manifesto.get("configuracao")
    declaradas = {str(c.get("chave")) for c in campos or [] if isinstance(c, dict)}
    for chamada in codigo.chamadas:
        if (chamada.nome == "config" and chamada.primeiro_texto and chamada.primeiro_texto not in declaradas
                and codigo_da_automacao(chamada.arquivo, projeto)):
            yield Achado("CONFIGURACAO_NAO_DECLARADA", ERRO, f"o código lê a configuração {chamada.primeiro_texto!r}, que "
                         "não está em configuracao: do automation.yaml (ao rodar, dá KeyError)",
                         projeto.relativo(chamada.arquivo), chamada.linha,
                         sugestao=f"declare em configuracao: - chave: {chamada.primeiro_texto} (rotulo, tipo, padrão)")


def ambiente_declarado(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    """1.3: toda variável de ambiente que o código lê está em ``ambiente`` (é por ali que o Portal mostra o que
    configurar e o Agent entrega ao processo). Antes do 1.3, só compara quem já declara ``ambiente`` (aviso)."""
    manifesto = projeto.manifesto
    if manifesto is None:
        return
    declaradas = manifesto.get("ambiente")
    if not _contrato_13(projeto) and not isinstance(declaradas, list):
        return
    from ..requisitos import analisar_lido

    gravidade = ERRO if _contrato_13(projeto) else AVISO
    nomes_declarados: set[str] = set()
    for variavel in analisar_lido(projeto, codigo).variaveis:
        if variavel.declarada:
            nomes_declarados.add(variavel.nome)
            if not variavel.no_codigo:
                yield Achado("VARIAVEL_SEM_USO", AVISO, f"a variável {variavel.nome} está em ambiente: e o código não a lê "
                             "pelo nome escrito", MANIFESTO, _linha_da_variavel(projeto, variavel.nome),
                             sugestao="apague a declaração ou leia a variável no código")
        elif variavel.no_codigo and variavel.na_execucao is not False:
            origem = next(o for o in variavel.origens if o.tipo == "codigo")
            yield Achado("VARIAVEL_NAO_DECLARADA", gravidade, f"o código lê a variável de ambiente {variavel.nome}, que não "
                         "está em ambiente: do automation.yaml (o Portal não a mostra na configuração e o Agent não a "
                         "entrega)", origem.arquivo, origem.linha,
                         sugestao=f"declare em ambiente: - nome: {variavel.nome} (descricao, tipo, obrigatorio; se vem de "
                                  "um segredo, segredo: {chave, campo})")
    segredos = {str(s.get("chave")) for s in manifesto.get("segredos") or [] if isinstance(s, dict)}
    for indice, variavel in enumerate(declaradas if isinstance(declaradas, list) else []):
        segredo = variavel.get("segredo") if isinstance(variavel, dict) else None
        if isinstance(segredo, dict) and segredo.get("chave") and str(segredo["chave"]) not in segredos:
            yield Achado("VARIAVEL_SEGREDO_NAO_DECLARADO", ERRO, f"a variável {variavel.get('nome')} vem do segredo "
                         f"{segredo['chave']!r}, que não está em segredos: do automation.yaml", MANIFESTO,
                         projeto.linha("ambiente", indice, "segredo"),
                         sugestao=f"declare em segredos: - chave: {segredo['chave']} (campos: [{segredo.get('campo')}])")
    persistencia = manifesto.get("persistencia")
    conexao = persistencia.get("conexao") if isinstance(persistencia, dict) else None
    if isinstance(conexao, dict):
        for nome in conexao.get("variaveis") or []:
            if isinstance(nome, str) and nome not in nomes_declarados:
                yield Achado("VARIAVEL_NAO_DECLARADA", gravidade, f"persistencia.conexao usa a variável {nome}, que não "
                             "está em ambiente:", MANIFESTO, projeto.linha("persistencia", "conexao", "variaveis"),
                             sugestao=f"declare em ambiente: - nome: {nome}")
        if isinstance(conexao.get("segredo"), str) and conexao["segredo"] not in segredos:
            yield Achado("SEGREDO_NAO_DECLARADO", ERRO, f"persistencia.conexao usa o segredo {conexao['segredo']!r}, que "
                         "não está em segredos: do automation.yaml", MANIFESTO,
                         projeto.linha("persistencia", "conexao", "segredo"),
                         sugestao=f"declare em segredos: - chave: {conexao['segredo']}")


def _linha_da_variavel(projeto: Projeto, nome: str) -> int | None:
    for indice, variavel in enumerate((projeto.manifesto or {}).get("ambiente") or []):
        if isinstance(variavel, dict) and variavel.get("nome") == nome:
            return projeto.linha("ambiente", indice)
    return None


ACOES_DE_MANUTENCAO_OBRIGATORIAS = ("validar", "backup", "restaurar")


def persistencia(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    """O que fica entre execuções está declarado (1.3), com as rotinas para o Portal proteger, copiar e transferir."""
    manifesto = projeto.manifesto
    if manifesto is None:
        return
    from ..requisitos import persistencia_no_codigo

    bloco = manifesto.get("persistencia") if isinstance(manifesto.get("persistencia"), dict) else None
    tipo = (bloco or {}).get("tipo") or "nenhuma"
    detectada = persistencia_no_codigo(projeto, codigo)
    if detectada and tipo == "nenhuma":
        primeira = detectada[0]
        yield Achado("PERSISTENCIA_NAO_DECLARADA", ERRO if _contrato_13(projeto) else AVISO,
                     f"o código abre banco ({primeira['tecnologia']}) e o automation.yaml não declara persistencia: o "
                     "Portal não sabe que há dados a proteger, copiar ou transferir", primeira["arquivo"], primeira["linha"],
                     sugestao="declare persistencia: {tipo: banco_local, tecnologia: sqlite, estrutura: 1, arquivos: "
                              "[dados/x.db]} e as rotinas em manutencao: (as prontas: portal_automacoes.dados.padrao)")
    rotinas = manifesto.get("manutencao") if isinstance(manifesto.get("manutencao"), dict) else {}
    if tipo in ("arquivos", "banco_local"):
        faltam = [acao for acao in ACOES_DE_MANUTENCAO_OBRIGATORIAS if not rotinas.get(acao)]
        if faltam:
            yield Achado("MANUTENCAO_INCOMPLETA", ERRO if _contrato_13(projeto) else AVISO,
                         f"persistencia {tipo} sem as rotinas {', '.join(faltam)} em manutencao: o Portal não consegue "
                         "fazer backup, restaurar nem conferir os dados", MANIFESTO,
                         projeto.linha("manutencao") or projeto.linha("persistencia"),
                         sugestao="aponte para as prontas, ex.: backup: portal_automacoes.dados.padrao:backup")
    for acao, funcao in rotinas.items():
        if not isinstance(funcao, str) or ":" not in funcao:
            continue  # o contrato já reclamou
        modulo, _, nome = funcao.partition(":")
        problema = _rotina_ausente(projeto, modulo, nome)
        if problema:
            yield Achado("MANUTENCAO_NAO_ENCONTRADA", ERRO, f"manutencao.{acao}: {problema}", MANIFESTO,
                         projeto.linha("manutencao", acao),
                         sugestao=f"crie def {nome}(m) em {modulo} ou corrija manutencao.{acao}")


def _rotina_ausente(projeto: Projeto, modulo: str, nome: str) -> str | None:
    """O motivo, se ``modulo:nome`` não existe. Módulo do próprio SDK (``portal_automacoes.``) é procurado no SDK
    instalado; o resto, no projeto, pela árvore sintática (nada do projeto é executado)."""
    if modulo.split(".")[0] == "portal_automacoes" and _achar_modulo(projeto.pasta, modulo) is None:
        import importlib

        try:
            existe = callable(getattr(importlib.import_module(modulo), nome, None))
        except ImportError:
            return f"o módulo {modulo} não existe no SDK {VERSAO_SDK}"
        return None if existe else f"{modulo} não define {nome} no SDK {VERSAO_SDK}"
    achado = _achar_modulo(projeto.pasta, modulo)
    if achado is None:
        return f"o módulo {modulo} não existe no projeto"
    return None if _define(achado[0], nome) else f"{modulo} não define {nome}"


def requisitos(projeto: Projeto, _: LeituraDoCodigo) -> Iterable[Achado]:
    bloco = (projeto.manifesto or {}).get("requisitos")
    programas = bloco.get("programas") if isinstance(bloco, dict) else None
    vistos: set[str] = set()
    for indice, programa in enumerate(programas if isinstance(programas, list) else []):
        chave = programa.get("id") if isinstance(programa, dict) else programa
        if isinstance(chave, str) and chave in vistos:
            yield Achado("PROGRAMA_REPETIDO", ERRO, f"o programa {chave!r} aparece duas vezes em requisitos.programas",
                         MANIFESTO, projeto.linha("requisitos", "programas", indice), sugestao="deixe uma declaração só")
        if isinstance(chave, str):
            vistos.add(chave)


# -- dependências ----------------------------------------------------------------------------------------------------

def dependencias(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    if not projeto.usa_python:
        return
    padrao = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}
    do_ambiente = _distribuicoes_do_ambiente()
    faltam: dict[str, tuple[Path, int]] = {}
    for modulo, onde in sorted(codigo.importacoes.items()):
        if modulo in padrao or modulo in codigo.modulos_locais or modulo == "portal_automacoes":
            continue
        onde = [o for o in onde if codigo_da_automacao(o[0], projeto) and o not in codigo.opcionais]
        if not onde:
            continue
        candidatos = {normalizar(modulo), normalizar(_distribuicao(modulo))}
        candidatos |= {normalizar(d) for d in do_ambiente.get(modulo, [])}
        if candidatos & set(projeto.dependencias):
            continue
        faltam[modulo] = onde[0]
    if faltam and not projeto.onde_dependencias:
        yield Achado("SEM_DEPENDENCIAS", ERRO, "o código usa bibliotecas de fora e o projeto não declara nenhuma: "
                     f"{', '.join(sorted(faltam))}", "pyproject.toml",
                     sugestao="liste em [project] dependencies do pyproject.toml, com versão")
        return
    for modulo, (arquivo, linha) in faltam.items():
        nome = _distribuicao(modulo)
        yield Achado("DEPENDENCIA_NAO_DECLARADA", AVISO, f"o código importa {modulo} e {nome} não está nas dependências "
                     f"({projeto.onde_dependencias})", projeto.relativo(arquivo), linha,
                     sugestao=f"acrescente {nome} às dependências (ou, se é do próprio projeto, confira o nome)")


def maquina_instala(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    """A máquina monta o Python só pelo ``requirements.txt`` (o Portal busca a wheel de cada linha), e o teste de
    prontidão "Bibliotecas instaladas" confere também o ``[project] dependencies`` do ``pyproject.toml``. Uma biblioteca
    pedida só no ``pyproject.toml`` não chega à máquina e reprova a implantação: o validador avisa antes de publicar.
    O SDK fica de fora (o Portal põe a wheel dele) e também o que só vale fora do Windows (marcador)."""
    requisitos = projeto.pasta / "requirements.txt"
    if not projeto.usa_python or projeto.pyproject is None or not requisitos.is_file():
        return

    dados = _toml(projeto.pyproject)
    pedidas = (dados.get("project") or {}).get("dependencies") if isinstance(dados.get("project"), dict) else None
    if not pedidas:
        return
    instaladas: set[str] = set()
    for linha in requisitos.read_text(encoding="utf-8", errors="replace").splitlines():
        linha = linha.split("#", 1)[0].split(" --hash")[0].strip().rstrip("\\").strip()
        lida = _NOME_DA_DEPENDENCIA.match(linha.split(";", 1)[0]) if linha and not linha.startswith("-") else None
        if lida:
            instaladas.add(normalizar(lida.group(1)))
    linhas = projeto.pyproject.splitlines()
    for especificacao in (str(p) for p in pedidas):
        requisito, _, marcador = especificacao.partition(";")
        lida = _NOME_DA_DEPENDENCIA.match(requisito)
        if not lida:
            continue
        nome = normalizar(lida.group(1))
        if nome == NOME_DO_SDK or nome in instaladas or not _vale_no_windows(marcador.strip()):
            continue
        linha = next((i for i, texto in enumerate(linhas, 1) if f'"{lida.group(1)}' in texto or f"'{lida.group(1)}" in texto),
                     None)
        yield Achado("DEPENDENCIA_FORA_DO_REQUIREMENTS", ERRO, f"o pyproject.toml pede {lida.group(1)}, que não está no "
                     "requirements.txt: a máquina instala só o requirements.txt, e o teste de prontidão "
                     "\"Bibliotecas instaladas\" reprova a implantação", "pyproject.toml", linha,
                     sugestao=f"acrescente {lida.group(1)}==<versão> ao requirements.txt; se ela só serve no PC de "
                     "desenvolvimento, mova-a para [project.optional-dependencies]")


def _vale_no_windows(marcador: str) -> bool:
    """O marcador da dependência vale na máquina (Windows)? Sem como avaliar, conta que vale (o teste da máquina avalia
    do mesmo jeito)."""
    if not marcador:
        return True
    try:
        from packaging.markers import Marker
    except ImportError:
        try:
            from pip._vendor.packaging.markers import Marker  # type: ignore[no-redef]
        except ImportError:
            return True
    try:
        return bool(Marker(marcador).evaluate({"sys_platform": "win32", "platform_system": "Windows", "os_name": "nt"}))
    except Exception:  # noqa: BLE001 - marcador que não se lê: o teste da máquina decide
        return True


@lru_cache(maxsize=1)
def _distribuicoes_do_ambiente() -> dict[str, list[str]]:
    """Import -> distribuição, do Python que roda o validador (lento: lido uma vez)."""
    try:
        from importlib.metadata import packages_distributions

        return dict(packages_distributions())
    except Exception:  # noqa: BLE001 - ambiente sem metadados: segue só com o mapa conhecido
        return {}


def _distribuicao(modulo: str) -> str:
    if modulo.startswith(("win32", "_win32")) or modulo in ("winerror", "pythonwin"):
        return "pywin32"
    return DISTRIBUICOES.get(modulo, modulo)


def compila(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    for arquivo, linha, mensagem in codigo.falhas:
        yield Achado("ARQUIVO_NAO_COMPILA", ERRO, f"erro de sintaxe: {mensagem}", projeto.relativo(arquivo), linha)


# -- segredos, caminhos e endereços ------------------------------------------------------------------------------------

def segredos(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    for arquivo in arquivos_de_texto(projeto.pasta):
        try:
            linhas = arquivo.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        de_teste = not codigo_da_automacao(arquivo, projeto)
        for numero, linha in enumerate(linhas, 1):
            achado = _SEGREDO_CONHECIDO.search(linha)
            valor = achado.group(1) if achado else None
            if valor is None and not de_teste:  # teste usa token de mentira à vontade: lá só os formatos conhecidos
                atribuido = _SEGREDO_ATRIBUIDO.search(linha)
                if atribuido and not _PARECE_EXEMPLO.search(atribuido.group(2)):
                    valor = atribuido.group(2)
            if valor is None:
                continue
            yield Achado("SEGREDO_NO_CODIGO", ERRO,
                         f"parece um segredo escrito no arquivo ({_mascarar(valor)})", projeto.relativo(arquivo), numero,
                         sugestao="guarde no cofre do Portal e leia com a.segredo('chave'); troque a senha se ela já foi "
                                  "para o Git")
    # 1.3: a variável declarada em ambiente com segredo: {chave, campo} vem do cofre (o Agent entrega o campo).
    do_cofre = {str(v.get("nome")) for v in (projeto.manifesto or {}).get("ambiente") or []
                if isinstance(v, dict) and isinstance(v.get("segredo"), dict)}
    for arquivo, linha, nome in codigo.ambiente:
        if (_VARIAVEL_SENSIVEL.search(nome) and not nome.startswith("PORTAL_") and nome not in do_cofre
                and codigo_da_automacao(arquivo, projeto)):
            yield Achado("CREDENCIAL_EM_VARIAVEL", AVISO, f"a credencial vem da variável de ambiente {nome}: fica fora do "
                         "cofre e precisa ser configurada em cada máquina", projeto.relativo(arquivo), linha,
                         sugestao="guarde no cofre do Portal e leia com a.segredo('chave')")


def _mascarar(valor: str) -> str:
    return f"{valor[:2]}…{len(valor)} caracteres"


def caminhos_e_enderecos(projeto: Projeto, codigo: LeituraDoCodigo) -> Iterable[Achado]:
    vistos: set[tuple[str, Path, int]] = set()
    for arquivo, linha, texto in codigo.textos:
        if not codigo_da_automacao(arquivo, projeto) or _EXEMPLO.search(texto):
            continue
        if _CAMINHO_ABSOLUTO.match(texto) and ("caminho", arquivo, linha) not in vistos:
            vistos.add(("caminho", arquivo, linha))
            programa = texto.lower().endswith(".exe")
            yield Achado("CAMINHO_ABSOLUTO", AVISO, f"caminho fixo da máquina: {texto[:80]}", projeto.relativo(arquivo), linha,
                         sugestao=("declare o programa em requisitos.programas e leia o caminho da configuração da máquina"
                                   if programa else "peça como parâmetro (tipo pasta), leia da configuração ou monte a "
                                   "partir da pasta da automação"))
        if _ENDERECO_FIXO.search(texto) and ("endereco", arquivo, linha) not in vistos:
            vistos.add(("endereco", arquivo, linha))
            yield Achado("ENDERECO_FIXO", AVISO, f"endereço da rede interna fixo no código: {texto[:80]}",
                         projeto.relativo(arquivo), linha,
                         sugestao="o endereço do Portal vem do SDK; outros endereços, da configuração da automação")


def limitar(achados: list[Achado]) -> list[Achado]:
    """Para ler no terminal: até ``MAXIMO_POR_CODIGO`` de cada código e um achado com quantos mais há."""
    contagem: dict[str, int] = {}
    saida: list[Achado] = []
    for achado in achados:
        contagem[achado.codigo] = contagem.get(achado.codigo, 0) + 1
        if contagem[achado.codigo] <= MAXIMO_POR_CODIGO:
            saida.append(achado)
    for codigo, total in contagem.items():
        if total > MAXIMO_POR_CODIGO:
            modelo = next(a for a in achados if a.codigo == codigo)
            saida.append(Achado(codigo, modelo.gravidade, f"e mais {total - MAXIMO_POR_CODIGO} ocorrência(s) iguais",
                                sugestao="rode com --json para ver todas"))
    return saida


REGRAS: list[Callable[[Projeto, LeituraDoCodigo], Iterable[Achado]]] = [
    manifesto, contrato, entrada, python, sdk, comunicacao, etapas, itens_e_parada, competencia, tempo_limite, testes,
    prontidao, dependencias, maquina_instala, compila, segredos, segredos_declarados, configuracao_declarada,
    requisitos, caminhos_e_enderecos, ambiente_declarado, persistencia,
]
