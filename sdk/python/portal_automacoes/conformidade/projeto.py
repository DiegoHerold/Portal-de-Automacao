"""O que o validador lê de um projeto de automação, uma vez só: o ``automation.yaml`` (com a linha de cada campo), as
dependências declaradas, os arquivos de código e o que o código faz com o SDK."""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MANIFESTO = "automation.yaml"
MANIFESTOS_ANTIGOS = ("portal/automacao.json", "automacao.json")
# Pastas que não são do projeto (ambientes, saídas, caches): ficam fora da leitura e do pacote.
IGNORADAS = {".git", ".venv", "venv", "env", "__pycache__", "build", "dist", ".pytest_cache", ".mypy_cache", ".ruff_cache",
             "node_modules", "dados", "execucoes", "saida", "logs", ".tox", ".idea", ".vscode"}
TIPOS_PYTHON = {"python-module", "python-function"}
NOME_DO_SDK = "portal-automacoes-sdk"
LIMITE_ARQUIVO_LIDO = 2 * 1024 * 1024


@dataclass
class Projeto:
    pasta: Path
    texto_do_manifesto: str | None = None
    manifesto: dict[str, Any] | None = None
    erro_de_leitura: tuple[str, int | None] | None = None  # (mensagem, linha)
    linhas: dict[tuple[Any, ...], int] = field(default_factory=dict)
    arquivos_python: list[Path] = field(default_factory=list)
    dependencias: dict[str, str] = field(default_factory=dict)  # nome normalizado -> especificação ("" sem versão)
    onde_dependencias: str | None = None  # pyproject.toml ou requirements.txt
    requires_python: str | None = None
    pyproject: str | None = None

    # -- leitura do manifesto -----------------------------------------------------------------------------------
    @property
    def identidade(self) -> dict[str, Any]:
        m = self.manifesto or {}
        bloco = m.get("automation")
        return bloco if isinstance(bloco, dict) else m

    @property
    def versao_do_contrato(self) -> tuple[int, ...]:
        """``schema_version`` como números (``'1.3'`` -> ``(1, 3)``; ``1`` -> ``(1, 0)``); sem ela, ``(1, 0)``."""
        numeros = tuple(int(n) for n in re.findall(r"\d+", str((self.manifesto or {}).get("schema_version") or "1")))
        return (numeros + (0,))[:2] if numeros else (1, 0)

    @property
    def entrada(self) -> dict[str, Any]:
        e = (self.manifesto or {}).get("entrypoint")
        return e if isinstance(e, dict) else {}

    @property
    def tipo_de_entrada(self) -> str:
        return str(self.entrada.get("type") or "")

    @property
    def usa_python(self) -> bool:
        if self.tipo_de_entrada in TIPOS_PYTHON:
            return True
        # Modo direto e pasta local também costumam ser Python: vale se há código Python no projeto.
        return self.tipo_de_entrada in {"externa", "local"} and bool(self.arquivos_python)

    @property
    def etapas_declaradas(self) -> list[str]:
        etapas = (self.manifesto or {}).get("etapas")
        if not isinstance(etapas, list):
            return []
        return [str(e.get("chave")) for e in etapas if isinstance(e, dict) and e.get("chave")]

    def linha(self, *caminho: Any) -> int | None:
        """A linha do campo no ``automation.yaml`` (ou do mais próximo que existir)."""
        partes = tuple(caminho)
        while partes:
            if partes in self.linhas:
                return self.linhas[partes]
            partes = partes[:-1]
        return None

    def relativo(self, arquivo: Path) -> str:
        try:
            return arquivo.relative_to(self.pasta).as_posix()
        except ValueError:
            return str(arquivo)


def ler(pasta: Path) -> Projeto:
    projeto = Projeto(pasta=pasta.resolve())
    _ler_manifesto(projeto)
    projeto.arquivos_python = sorted(_arquivos(projeto.pasta, (".py",)))
    _ler_dependencias(projeto)
    return projeto


def arquivos_de_texto(pasta: Path) -> list[Path]:
    """Código e configuração onde um segredo poderia ter ficado escrito."""
    return sorted(_arquivos(pasta, (".py", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg", ".ps1", ".txt", ".md")))


def _arquivos(pasta: Path, extensoes: tuple[str, ...]) -> list[Path]:
    saida: list[Path] = []
    for caminho in pasta.rglob("*"):
        partes = caminho.relative_to(pasta).parts
        if any(p in IGNORADAS or p.endswith(".egg-info") for p in partes[:-1]):
            continue
        if caminho.is_file() and caminho.suffix.lower() in extensoes and caminho.stat().st_size <= LIMITE_ARQUIVO_LIDO:
            saida.append(caminho)
    return saida


def _ler_manifesto(projeto: Projeto) -> None:
    arquivo = projeto.pasta / MANIFESTO
    if not arquivo.is_file():
        return
    try:
        import yaml
    except ImportError:  # o extra "direto" do SDK traz o PyYAML
        projeto.erro_de_leitura = ("falta o PyYAML para ler o automation.yaml (instale o SDK com [direto])", None)
        return
    try:
        texto = arquivo.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        projeto.erro_de_leitura = (f"não deu para ler o arquivo: {exc}", None)
        return
    projeto.texto_do_manifesto = texto
    try:
        dados = yaml.safe_load(texto)
        no = yaml.compose(texto)
    except yaml.YAMLError as exc:
        marca = getattr(exc, "problem_mark", None)
        linha = marca.line + 1 if marca is not None else None
        projeto.erro_de_leitura = (f"YAML inválido: {getattr(exc, 'problem', None) or exc}", linha)
        return
    if not isinstance(dados, dict):
        projeto.erro_de_leitura = ("o automation.yaml precisa ser um mapeamento (campo: valor)", 1)
        return
    projeto.manifesto = dados
    if no is not None:
        _mapear_linhas(no, (), projeto.linhas)


def _mapear_linhas(no: Any, caminho: tuple[Any, ...], linhas: dict[tuple[Any, ...], int]) -> None:
    import yaml

    linhas[caminho] = no.start_mark.line + 1
    if isinstance(no, yaml.MappingNode):
        for chave, valor in no.value:
            nome = chave.value
            _mapear_linhas(valor, (*caminho, nome), linhas)
            linhas[(*caminho, nome)] = chave.start_mark.line + 1  # a linha da chave, não a do valor
    elif isinstance(no, yaml.SequenceNode):
        for indice, valor in enumerate(no.value):
            _mapear_linhas(valor, (*caminho, indice), linhas)


# -- dependências ------------------------------------------------------------------------------------------------

_NOME_DA_DEPENDENCIA = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?\s*(.*)$")


def normalizar(nome: str) -> str:
    return re.sub(r"[-_.]+", "-", nome).lower()


def _ler_dependencias(projeto: Projeto) -> None:
    pyproject = projeto.pasta / "pyproject.toml"
    if pyproject.is_file():
        texto = pyproject.read_text(encoding="utf-8", errors="replace")
        projeto.pyproject = texto
        dados = _toml(texto)
        projeto_toml = dados.get("project") if isinstance(dados.get("project"), dict) else {}
        projeto.requires_python = projeto_toml.get("requires-python")
        for item in projeto_toml.get("dependencies") or []:
            _acrescentar(projeto, str(item))
        for extras in (projeto_toml.get("optional-dependencies") or {}).values():
            for item in extras or []:
                _acrescentar(projeto, str(item))
        if projeto.dependencias or "dependencies" in projeto_toml:
            projeto.onde_dependencias = "pyproject.toml"
    for nome in ("requirements.txt", "requirements.in", "requirements-dev.txt"):
        arquivo = projeto.pasta / nome
        if arquivo.is_file():
            for linha in arquivo.read_text(encoding="utf-8", errors="replace").splitlines():
                linha = linha.split("#", 1)[0].strip()
                if linha and not linha.startswith("-"):
                    _acrescentar(projeto, linha.split(" --hash")[0])
            projeto.onde_dependencias = projeto.onde_dependencias or nome


def _acrescentar(projeto: Projeto, especificacao: str) -> None:
    lida = _NOME_DA_DEPENDENCIA.match(especificacao.split(";", 1)[0])
    if lida:
        resto = lida.group(3).strip()
        if resto.startswith("@"):
            resto = ""  # instalação por URL (ex.: o zip do GitHub): sem versão
        projeto.dependencias[normalizar(lida.group(1))] = resto


def _toml(texto: str) -> dict[str, Any]:
    try:
        import tomllib  # Python 3.11+
    except ImportError:  # 3.10: leitura simples do que o validador usa
        return _toml_simples(texto)
    try:
        return tomllib.loads(texto)
    except tomllib.TOMLDecodeError:
        return {}


def _toml_simples(texto: str) -> dict[str, Any]:
    """Só o que o validador usa do ``[project]``: ``requires-python`` e ``dependencies``."""
    projeto: dict[str, Any] = {}
    secao = None
    lista: list[str] | None = None
    textos = re.compile(r"\"([^\"]+)\"|'([^']+)'")
    for linha in texto.splitlines():
        crua = linha.split("#", 1)[0].strip()
        if lista is not None:
            lista.extend(a or b for a, b in textos.findall(crua))
            if "]" in crua:
                lista = None
            continue
        if crua.startswith("["):
            secao = crua.strip("[]").strip()
        elif secao == "project" and "=" in crua:
            chave, valor = (p.strip() for p in crua.split("=", 1))
            if chave == "requires-python":
                projeto["requires-python"] = valor.strip("\"'")
            elif chave == "dependencies":
                lista = projeto.setdefault("dependencies", [])
                lista.extend(a or b for a, b in textos.findall(valor))
                if "]" in valor:
                    lista = None
    return {"project": projeto}


# -- o que o código faz ------------------------------------------------------------------------------------------

@dataclass
class Chamada:
    arquivo: Path
    linha: int
    nome: str  # o atributo ou a função chamada
    primeiro_texto: str | None  # o primeiro argumento, quando é um texto fixo
    nomeados: tuple[str, ...] = ()  # os argumentos passados pelo nome


@dataclass
class LeituraDoCodigo:
    importacoes: dict[str, list[tuple[Path, int]]] = field(default_factory=dict)  # módulo de cima -> onde
    opcionais: set[tuple[Path, int]] = field(default_factory=set)  # imports dentro de try/except ImportError
    chamadas: list[Chamada] = field(default_factory=list)
    textos: list[tuple[Path, int, str]] = field(default_factory=list)  # textos fixos do código
    ambiente: list[tuple[Path, int, str]] = field(default_factory=list)  # variáveis de ambiente lidas
    modulos_locais: set[str] = field(default_factory=set)
    falhas: list[tuple[Path, int, str]] = field(default_factory=list)  # arquivos que não compilam


def ler_codigo(projeto: Projeto) -> LeituraDoCodigo:
    leitura = LeituraDoCodigo()
    leitura.modulos_locais = _modulos_locais(projeto)
    for arquivo in projeto.arquivos_python:
        try:
            arvore = ast.parse(arquivo.read_text(encoding="utf-8", errors="replace"), filename=str(arquivo))
        except SyntaxError as exc:
            leitura.falhas.append((arquivo, exc.lineno or 1, exc.msg))
            continue
        for no in ast.walk(arvore):
            if isinstance(no, ast.Try) and any(_pega_importerror(h) for h in no.handlers):
                for dentro in no.body:
                    for sub in ast.walk(dentro):
                        if isinstance(sub, (ast.Import, ast.ImportFrom)):
                            leitura.opcionais.add((arquivo, sub.lineno))
            if isinstance(no, ast.Import):
                for nome in no.names:
                    leitura.importacoes.setdefault(nome.name.split(".")[0], []).append((arquivo, no.lineno))
            elif isinstance(no, ast.ImportFrom) and no.module and not no.level:
                leitura.importacoes.setdefault(no.module.split(".")[0], []).append((arquivo, no.lineno))
            elif isinstance(no, ast.Call):
                nome = no.func.attr if isinstance(no.func, ast.Attribute) else no.func.id if isinstance(no.func, ast.Name) else None
                if nome:
                    primeiro = no.args[0].value if no.args and isinstance(no.args[0], ast.Constant) and isinstance(no.args[0].value, str) else None
                    leitura.chamadas.append(Chamada(arquivo, no.lineno, nome, primeiro,
                                                    tuple(k.arg for k in no.keywords if k.arg)))
                    if nome in ("getenv", "get") and primeiro and _e_ambiente(no.func):
                        leitura.ambiente.append((arquivo, no.lineno, primeiro))
            elif isinstance(no, ast.Subscript) and _e_environ(no.value):
                chave = no.slice
                if isinstance(chave, ast.Constant) and isinstance(chave.value, str):
                    leitura.ambiente.append((arquivo, no.lineno, chave.value))
            elif isinstance(no, ast.Constant) and isinstance(no.value, str) and len(no.value) <= 400:
                leitura.textos.append((arquivo, getattr(no, "lineno", 1), no.value))
    return leitura


def _pega_importerror(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    tipos = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(isinstance(t, ast.Name) and t.id in ("ImportError", "ModuleNotFoundError", "Exception") for t in tipos)


def _e_environ(no: ast.AST) -> bool:
    return (isinstance(no, ast.Attribute) and no.attr == "environ") or (isinstance(no, ast.Name) and no.id == "environ")


def _e_ambiente(func: ast.AST) -> bool:
    if isinstance(func, ast.Attribute):
        if func.attr == "getenv":
            return True
        return func.attr == "get" and _e_environ(func.value)
    return isinstance(func, ast.Name) and func.id == "getenv"


def _modulos_locais(projeto: Projeto) -> set[str]:
    """Módulos do próprio projeto (na raiz, em src/ e em application/): não são dependências."""
    locais: set[str] = set()
    for base in (projeto.pasta, projeto.pasta / "src", projeto.pasta / "application"):
        if not base.is_dir():
            continue
        for filho in base.iterdir():
            if filho.name in IGNORADAS:
                continue
            if filho.is_dir() and ((filho / "__init__.py").is_file() or any(filho.glob("*.py"))):
                locais.add(filho.name)
            elif filho.suffix == ".py":
                locais.add(filho.stem)
    return locais


def ler_json(arquivo: Path) -> Any:
    try:
        return json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
