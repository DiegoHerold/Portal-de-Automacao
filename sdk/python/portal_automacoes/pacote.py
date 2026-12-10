"""Empacotador único das automações: decide o que vai para as máquinas, monta o pacote e diz por quê.

    portal-automacoes pacote [pasta] [--saida pacote.zip] [--json]

O mesmo código roda no PC (este comando), no Portal ao publicar do GitHub e no Portal ao publicar uma pasta local
pelo navegador. Por isso a decisão trabalha sobre uma **lista de arquivos** (caminho e tamanho) e o texto dos arquivos
de regra (``.gitignore``, ``.deployignore`` e ``automation.yaml``): o navegador manda só essa lista, o Portal decide e
só os arquivos que entram são enviados.

Ordem de precedência, da mais forte para a mais fraca:

1. **Segurança**: chaves, certificados com chave, ``.env``, cofres de senha e o histórico do Git nunca entram, nem
   com ``publicacao.incluir``.
2. **Sempre fora**: ambientes Python (qualquer pasta com ``pyvenv.cfg``, ``.venv``, ``venv``), ``node_modules`` e
   caches. O Agent refaz o ambiente na máquina com as dependências declaradas.
3. ``publicacao.incluir`` do ``automation.yaml``: põe de volta o que as regras abaixo tirariam.
4. Padrões do Portal, ``.gitignore``, ``.deployignore`` e ``publicacao.excluir``, nessa ordem e com a regra do Git
   (a última linha que casa decide; ``!`` traz de volta; pasta fora leva tudo o que há nela).
5. O resto entra.

O pacote sai determinístico (arquivos em ordem, data fixa): o mesmo conteúdo dá o mesmo ZIP, e o
``conteudo_sha256`` (a lista de arquivos com o hash de cada um) identifica o conteúdo mesmo quando o ZIP vem de
outro lugar. Nada aqui executa o código da automação.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable

from .conformidade.achado import AVISO, ERRO, Achado

FORMATO = "portal-automacoes/publicacao@1"
VERSAO_DAS_REGRAS = 1
MANIFESTO = "automation.yaml"
ARQUIVOS_DE_REGRA = (".gitignore", ".deployignore")
# Lidos da raiz além das regras: o manifesto e o que a máquina usa para montar o Python.
TEXTOS_DA_RAIZ = (MANIFESTO, ".python-version", "requirements.txt")
TIPOS_INSTALADOS_EM_PYTHON = {"python-module", "python-function"}
PASTA_DAS_WHEELS = "wheels"
BASES_DO_CODIGO = ("", "application", "src")  # as mesmas do prontidao: onde o código Python pode morar
LIMITE_DO_ARQUIVO = 50 * 1024 * 1024  # acima disso: aviso (arquivo grande vai para todas as máquinas)
LIMITE_DO_ARQUIVO_NO_PORTAL = 100 * 1024 * 1024  # acima disso o Portal recusa (zip_validator.MAX_FILE_SIZE_BYTES)
LIMITE_DO_PACOTE = 200 * 1024 * 1024  # soma do que entra; acima disso não publica
LIMITE_DE_ARQUIVOS = 5_000  # o mesmo do Portal (zip_validator.MAX_FILES)
LIMITE_DA_VARREDURA = 5 * 1024 * 1024  # arquivos maiores não são lidos atrás de segredos
DATA_FIXA = (1980, 1, 1, 0, 0, 0)

# Origens da decisão (o relatório agrupa por elas).
SEGURANCA = "seguranca"
SEMPRE_FORA = "sempre_fora"
PADRAO = "padrao"
INCLUIR = "publicacao.incluir"
EXCLUIR = "publicacao.excluir"
INCLUIDO = "incluido"

# -- regras fixas ---------------------------------------------------------------------------------------------------
# (padrão no estilo do .gitignore, motivo). Casam com o nome em qualquer pasta, salvo quando têm "/" no meio.
REGRAS_DE_SEGURANCA: tuple[tuple[str, str], ...] = (
    (".git/", "histórico do Git (pode ter senhas apagadas de versões antigas)"),
    (".hg/", "histórico do controle de versão"),
    (".svn/", "histórico do controle de versão"),
    (".ssh/", "chaves de acesso SSH"),
    (".aws/", "credenciais da AWS"),
    (".azure/", "credenciais do Azure"),
    (".env", "variáveis de ambiente costumam ter senhas"),
    (".env.*", "variáveis de ambiente costumam ter senhas"),
    ("*.pem", "chave ou certificado com chave"),
    ("*.key", "chave privada"),
    ("*.pfx", "certificado com chave privada"),
    ("*.p12", "certificado com chave privada"),
    ("*.jks", "cofre de chaves Java"),
    ("*.keystore", "cofre de chaves"),
    ("*.ppk", "chave privada do PuTTY"),
    ("id_rsa*", "chave privada SSH"),
    ("id_dsa*", "chave privada SSH"),
    ("id_ecdsa*", "chave privada SSH"),
    ("id_ed25519*", "chave privada SSH"),
    ("*.kdbx", "cofre de senhas"),
    ("*.kdb", "cofre de senhas"),
    (".netrc", "senhas de acesso a servidores"),
    ("_netrc", "senhas de acesso a servidores"),
    (".pypirc", "senha do repositório de pacotes"),
    (".npmrc", "token do repositório de pacotes"),
    (".git-credentials", "senhas do Git"),
    ("credentials.json", "credenciais de acesso"),
    ("client_secret*.json", "segredo de aplicativo OAuth"),
    ("token.json", "token de acesso salvo"),
    ("secrets.json", "segredos"),
    ("secrets.yaml", "segredos"),
    ("secrets.yml", "segredos"),
    (".secrets", "segredos"),
)
# Modelos de .env (sem valores) podem ir: servem de documentação.
MODELOS_DE_ENV = {".env.example", ".env.sample", ".env.template", ".env.modelo", ".env.exemplo"}

PASTAS_SEMPRE_FORA: dict[str, str] = {
    ".venv": "ambiente Python (o Agent refaz na máquina com as dependências declaradas)",
    "venv": "ambiente Python (o Agent refaz na máquina com as dependências declaradas)",
    "__pycache__": "cache do Python",
    "node_modules": "bibliotecas do Node (refeitas na máquina)",
    ".pytest_cache": "cache dos testes",
    ".mypy_cache": "cache do verificador de tipos",
    ".ruff_cache": "cache do verificador de estilo",
    ".tox": "ambientes de teste",
    ".nox": "ambientes de teste",
}
MOTIVO_DO_AMBIENTE = "ambiente Python (tem pyvenv.cfg; o Agent refaz na máquina com as dependências declaradas)"

# Padrões do Portal: tiram o que não serve na máquina, e o projeto pode trazer de volta (publicacao.incluir ou "!").
PADROES_DO_PORTAL: tuple[tuple[str, str], ...] = (
    ("*.pyc", "código compilado (a máquina gera de novo)"),
    ("*.pyo", "código compilado (a máquina gera de novo)"),
    ("*.egg-info/", "metadados de instalação local"),
    ("build/", "saída de compilação"),
    ("dist/", "saída de compilação"),
    ("htmlcov/", "relatório de cobertura dos testes"),
    (".coverage", "dados de cobertura dos testes"),
    (".idea/", "configuração do editor"),
    (".vscode/", "configuração do editor"),
    (".github/", "configuração do GitHub (não roda na máquina)"),
    ("tests/", "testes do desenvolvimento (não rodam nas máquinas; os de prontidão ficam no código)"),
    ("test/", "testes do desenvolvimento (não rodam nas máquinas; os de prontidão ficam no código)"),
    ("dados/", "dados locais desta máquina"),
    ("execucoes/", "registros de execuções"),
    ("saida/", "arquivos gerados pela automação"),
    ("logs/", "registros de execuções"),
    ("*.log", "registro de execução"),
    ("*.db", "banco de dados local"),
    ("*.sqlite", "banco de dados local"),
    ("*.sqlite3", "banco de dados local"),
    ("*.tmp", "arquivo temporário"),
    ("~$*", "arquivo de bloqueio do Office"),
    (".DS_Store", "arquivo do sistema"),
    ("Thumbs.db", "arquivo do sistema"),
    ("desktop.ini", "arquivo do sistema"),
)

_SEGREDO_CONHECIDO = re.compile(
    rb"(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|gho_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}"
    rb"|xox[abpr]-[A-Za-z0-9-]{10,}|-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"
    rb"|AccountKey=[A-Za-z0-9+/=]{40,}|sk-[A-Za-z0-9]{32,})")
_NOMES_RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_CARACTERES_PROIBIDOS = re.compile(r'[<>:"|?*\x00-\x1f\\]')
LIMITE_DO_CAMINHO = 200  # a máquina instala em pastas fundas; o Windows sem caminho longo para em 260


class PacoteInvalido(ValueError):
    """O conteúdo não pode virar pacote (caminho perigoso, arquivo mudou durante o empacotamento...)."""


# -- regras no estilo do .gitignore ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Regra:
    padrao: str
    regex: re.Pattern[str]
    negada: bool
    so_pasta: bool
    base: str  # pasta do arquivo de regra ("" na raiz)
    origem: str  # SEGURANCA, PADRAO, ".gitignore", ".deployignore", EXCLUIR, INCLUIR
    onde: str  # "sub/.gitignore:3", "automation.yaml", "padrão do Portal"
    motivo: str

    def casa(self, caminho: str, pasta: bool) -> bool:
        if self.so_pasta and not pasta:
            return False
        if self.base:
            if not caminho.startswith(self.base + "/"):
                return False
            caminho = caminho[len(self.base) + 1:]
        return self.regex.match(caminho) is not None


def _glob(segmento: str) -> str:
    saida, i = [], 0
    while i < len(segmento):
        c = segmento[i]
        if c == "\\" and i + 1 < len(segmento):
            saida.append(re.escape(segmento[i + 1]))
            i += 2
            continue
        if c == "*":
            while i + 1 < len(segmento) and segmento[i + 1] == "*":
                i += 1  # "**" no meio de um nome vale como "*"
            saida.append("[^/]*")
        elif c == "?":
            saida.append("[^/]")
        elif c == "[":
            fim = segmento.find("]", i + 2 if segmento[i + 1:i + 2] in ("!", "^") else i + 1)
            if fim == -1:
                saida.append(re.escape(c))
            else:
                classe = segmento[i + 1:fim]
                if classe[:1] in ("!", "^"):
                    classe = "^" + classe[1:]
                saida.append("[" + classe.replace("\\", "\\\\") + "]")
                i = fim
        else:
            saida.append(re.escape(c))
        i += 1
    return "".join(saida)


def compilar(linha: str, *, base: str = "", origem: str, onde: str, motivo: str = "") -> Regra | None:
    """Uma linha de .gitignore vira regra (``None`` para linha vazia ou comentário)."""
    texto = linha.rstrip("\n\r")
    if not texto.strip() or texto.startswith("#"):
        return None
    # espaços no fim não contam, a não ser escapados
    while texto.endswith(" ") and not texto.endswith("\\ "):
        texto = texto[:-1]
    negada = texto.startswith("!")
    if negada:
        texto = texto[1:]
    elif texto.startswith("\\!") or texto.startswith("\\#"):
        texto = texto[1:]
    so_pasta = texto.endswith("/")
    texto = texto.rstrip("/")
    if not texto:
        return None
    ancorada = "/" in texto
    texto = texto.lstrip("/")
    segmentos = texto.split("/")
    partes: list[str] = []
    for indice, segmento in enumerate(segmentos):
        ultimo = indice == len(segmentos) - 1
        if segmento == "**":
            partes.append(".*" if ultimo else "(?:.*/)?")
        else:
            partes.append(_glob(segmento) + ("" if ultimo else "/"))
    regex = ("" if ancorada else "(?:.*/)?") + "".join(partes)
    return Regra(linha.strip(), re.compile(f"^{regex}$", re.DOTALL), negada, so_pasta, base, origem, onde,
                 motivo or linha.strip())


def regras_do_texto(texto: str, *, base: str, origem: str, arquivo: str) -> list[Regra]:
    regras = []
    for numero, linha in enumerate(texto.splitlines(), 1):
        regra = compilar(linha, base=base, origem=origem, onde=f"{arquivo}:{numero}")
        if regra is not None:
            regras.append(regra)
    return regras


def _fixas(tabela: Iterable[tuple[str, str]], origem: str, onde: str) -> list[Regra]:
    return [r for padrao, motivo in tabela if (r := compilar(padrao, origem=origem, onde=onde, motivo=motivo))]


_SEGURANCA = _fixas(REGRAS_DE_SEGURANCA, SEGURANCA, "regra de segurança")
_PADROES = _fixas(PADROES_DO_PORTAL, PADRAO, "padrão do Portal")


# -- entrada, decisão e plano ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Arquivo:
    caminho: str  # relativo à raiz do projeto, com "/"
    tamanho: int
    # Mais de 1: uma pasta que nunca entra (Git, ambiente, cache) somada numa linha só, em "<pasta>/…" ou
    # "<pasta>/pyvenv.cfg". O navegador e o ``listar`` mandam assim para não listar milhares de arquivos.
    quantos: int = 1


@dataclass
class Exclusao:
    """Um arquivo ou uma pasta inteira que fica fora, com o motivo."""
    caminho: str  # "pasta/" quando é a pasta toda
    arquivos: int
    tamanho: int
    origem: str
    motivo: str
    regra: str | None = None
    onde: str | None = None

    @property
    def sensivel(self) -> bool:
        return self.origem == SEGURANCA

    def como_dict(self) -> dict[str, Any]:
        return {"caminho": self.caminho, "arquivos": self.arquivos, "tamanho": self.tamanho, "origem": self.origem,
                "motivo": self.motivo, "regra": self.regra, "onde": self.onde, "sensivel": self.sensivel}


@dataclass
class Plano:
    incluidos: list[Arquivo] = field(default_factory=list)
    trazidos_de_volta: dict[str, str] = field(default_factory=dict)  # caminho -> regra do publicacao.incluir
    excluidos: list[Exclusao] = field(default_factory=list)
    pendencias: list[Achado] = field(default_factory=list)
    automacao: dict[str, Any] = field(default_factory=dict)

    @property
    def tamanho_incluido(self) -> int:
        return sum(a.tamanho for a in self.incluidos)

    @property
    def tamanho_excluido(self) -> int:
        return sum(e.tamanho for e in self.excluidos)

    @property
    def arquivos_excluidos(self) -> int:
        return sum(e.arquivos for e in self.excluidos)

    @property
    def sensiveis(self) -> list[Exclusao]:
        return [e for e in self.excluidos if e.sensivel]

    @property
    def ok(self) -> bool:
        return not any(p.gravidade == ERRO for p in self.pendencias)

    def caminhos(self) -> list[str]:
        return [a.caminho for a in self.incluidos]

    def maiores(self, quantos: int = 10) -> list[Arquivo]:
        return sorted(self.incluidos, key=lambda a: (-a.tamanho, a.caminho))[:quantos]

    def motivos(self) -> list[dict[str, Any]]:
        """As exclusões somadas por motivo, do que mais pesa para o que menos pesa."""
        grupos: dict[tuple[str, str], dict[str, Any]] = {}
        for e in self.excluidos:
            g = grupos.setdefault((e.origem, e.motivo), {"origem": e.origem, "motivo": e.motivo, "arquivos": 0,
                                                         "tamanho": 0, "exemplos": []})
            g["arquivos"] += e.arquivos
            g["tamanho"] += e.tamanho
            if len(g["exemplos"]) < 5:
                g["exemplos"].append(e.caminho)
        return sorted(grupos.values(), key=lambda g: (-g["tamanho"], -g["arquivos"], g["motivo"]))

    def como_dict(self) -> dict[str, Any]:
        return {
            "formato": FORMATO, "regras": VERSAO_DAS_REGRAS, "automacao": self.automacao, "ok": self.ok,
            "incluidos": {"arquivos": len(self.incluidos), "tamanho": self.tamanho_incluido,
                          "lista": [{"caminho": a.caminho, "tamanho": a.tamanho,
                                     "trazido_por": self.trazidos_de_volta.get(a.caminho)} for a in self.incluidos]},
            "excluidos": {"arquivos": self.arquivos_excluidos, "tamanho": self.tamanho_excluido,
                          "lista": [e.como_dict() for e in self.excluidos]},
            "maiores": [{"caminho": a.caminho, "tamanho": a.tamanho} for a in self.maiores()],
            "motivos": self.motivos(),
            "sensiveis": [e.como_dict() for e in self.sensiveis],
            "pendencias": [_achado(p) for p in self.pendencias],
        }


def _achado(achado: Achado) -> dict[str, Any]:
    return achado.como_dict()  # com o impacto


class _Decisor:
    """Aplica as regras a caminhos (pastas antes do que há dentro delas)."""

    def __init__(self, textos: dict[str, str], incluir: list[str], excluir: list[str], ambientes: set[str]):
        self.ambientes = ambientes  # pastas que têm pyvenv.cfg
        self.regras: list[Regra] = list(_PADROES)
        for nome in ARQUIVOS_DE_REGRA:
            arquivos = sorted((c for c in textos if PurePosixPath(c).name == nome), key=lambda c: (c.count("/"), c))
            for arquivo in arquivos:
                base = str(PurePosixPath(arquivo).parent)
                self.regras += regras_do_texto(textos[arquivo], base="" if base == "." else base, origem=nome,
                                               arquivo=arquivo)
        for indice, padrao in enumerate(excluir):
            if (r := compilar(padrao, origem=EXCLUIR, onde=f"{MANIFESTO} (publicacao.excluir[{indice}])",
                              motivo="publicacao.excluir do automation.yaml")):
                self.regras.append(r)
        self.incluir = [r for i, p in enumerate(incluir)
                        if (r := compilar(p, origem=INCLUIR, onde=f"{MANIFESTO} (publicacao.incluir[{i}])"))]
        self._pastas: dict[str, Regra | Exclusao | None] = {}

    @staticmethod
    def seguranca(caminho: str, pasta: bool) -> Regra | None:
        nome = caminho.rsplit("/", 1)[-1]
        if not pasta and nome.lower() in MODELOS_DE_ENV:
            return None
        for regra in _SEGURANCA:
            if regra.casa(caminho, pasta) or regra.casa(caminho.lower(), pasta):
                return regra
        return None

    def sempre_fora(self, caminho: str) -> str | None:
        nome = caminho.rsplit("/", 1)[-1]
        if caminho in self.ambientes:
            return MOTIVO_DO_AMBIENTE
        return PASTAS_SEMPRE_FORA.get(nome)

    def ignorada(self, caminho: str, pasta: bool) -> Regra | None:
        """A regra que tira o caminho (a última que casa), ou None se ele fica."""
        decisiva: Regra | None = None
        for regra in self.regras:
            if regra.casa(caminho, pasta):
                decisiva = regra
        return decisiva if decisiva is not None and not decisiva.negada else None

    def trazido(self, caminho: str) -> Regra | None:
        for regra in self.incluir:
            if not regra.negada and regra.casa(caminho, False):
                return regra
        return None

    def pasta(self, caminho: str) -> Regra | Exclusao | None:
        """O que tira a pasta (dela ou de uma pasta acima), com cache."""
        if caminho in self._pastas:
            return self._pastas[caminho]
        pai = caminho.rsplit("/", 1)[0] if "/" in caminho else ""
        acima = self.pasta(pai) if pai else None
        if acima is not None:
            decisao = acima
        elif (r := self.seguranca(caminho, True)) is not None:
            decisao = r
        elif (motivo := self.sempre_fora(caminho)) is not None:
            decisao = Exclusao(caminho + "/", 0, 0, SEMPRE_FORA, motivo)
        else:
            decisao = self.ignorada(caminho, True)
        self._pastas[caminho] = decisao
        return decisao


def _texto_do_manifesto(textos: dict[str, str]) -> dict[str, Any]:
    texto = textos.get(MANIFESTO)
    if not texto:
        return {}
    try:
        import yaml
    except ImportError:  # sem PyYAML: as regras do manifesto não entram, e o validador avisa
        return {}
    try:
        dados = yaml.safe_load(texto)
    except yaml.YAMLError:
        return {}
    return dados if isinstance(dados, dict) else {}


def _lista(valor: Any) -> list[str]:
    return [str(v) for v in valor if isinstance(v, (str, int, float))] if isinstance(valor, list) else []


def decidir(arquivos: Iterable[Arquivo], textos: dict[str, str] | None = None, *,
            limite_do_pacote: int = LIMITE_DO_PACOTE, dependencias_pelo_portal: bool = False) -> Plano:
    """Decide arquivo por arquivo o que entra. ``textos`` traz o conteúdo dos arquivos de regra (``.gitignore``,
    ``.deployignore`` em qualquer pasta e o ``automation.yaml`` da raiz), indexado pelo caminho relativo.
    ``dependencias_pelo_portal``: o Portal busca as wheels e o hash de cada dependência ao publicar
    (``portal_automacoes.dependencias``); basta a versão exata no ``requirements.txt``."""
    textos = dict(textos or {})
    lista = sorted(arquivos, key=lambda a: a.caminho)
    plano = Plano()
    vistos: dict[str, str] = {}
    validos: list[Arquivo] = []
    for arquivo in lista:
        problema = problema_no_caminho(arquivo.caminho)
        if problema:
            plano.pendencias.append(Achado("CAMINHO_INVALIDO", ERRO, f"o caminho não serve numa máquina Windows: {problema}",
                                           arquivo.caminho, sugestao="renomeie o arquivo ou tire-o do projeto"))
            continue
        chave = arquivo.caminho.lower()
        if chave in vistos:
            plano.pendencias.append(Achado("CAMINHO_REPETIDO", ERRO, f"{vistos[chave]} e {arquivo.caminho} só diferem em "
                                           "maiúsculas: no Windows os dois são o mesmo arquivo", arquivo.caminho,
                                           sugestao="renomeie um deles"))
            continue
        vistos[chave] = arquivo.caminho
        validos.append(arquivo)

    manifesto = _texto_do_manifesto(textos)
    publicacao = manifesto.get("publicacao") if isinstance(manifesto.get("publicacao"), dict) else {}
    ambientes = {str(PurePosixPath(a.caminho).parent) for a in validos if PurePosixPath(a.caminho).name == "pyvenv.cfg"}
    decisor = _Decisor(textos, _lista(publicacao.get("incluir")), _lista(publicacao.get("excluir")), ambientes)
    identidade = manifesto.get("automation") if isinstance(manifesto.get("automation"), dict) else manifesto
    plano.automacao = {k: identidade.get(k) for k in ("id", "name", "version") if identidade.get(k) is not None}

    agrupadas: dict[str, Exclusao] = {}
    for arquivo in validos:
        pai = arquivo.caminho.rsplit("/", 1)[0] if "/" in arquivo.caminho else ""
        fora_pasta = decisor.pasta(pai) if pai else None
        seguranca = decisor.seguranca(arquivo.caminho, False)
        if isinstance(fora_pasta, Regra) and fora_pasta.origem == SEGURANCA:
            seguranca = fora_pasta
        if seguranca is not None:
            _excluir(plano, agrupadas, arquivo, fora_pasta if seguranca is fora_pasta else None, seguranca)
            continue
        if isinstance(fora_pasta, Exclusao):  # sempre fora: nem o incluir traz de volta
            _agrupar(agrupadas, fora_pasta, arquivo)
            continue
        trazido = decisor.trazido(arquivo.caminho)
        regra = fora_pasta if fora_pasta is not None else decisor.ignorada(arquivo.caminho, False)
        if regra is not None and trazido is None:
            _excluir(plano, agrupadas, arquivo, fora_pasta, regra)
            continue
        if regra is not None and trazido is not None:
            plano.trazidos_de_volta[arquivo.caminho] = trazido.padrao
        if arquivo.quantos != 1:  # uma soma só vale para pasta que nunca entra
            plano.pendencias.append(Achado("LISTA_INVALIDA", ERRO, "uma pasta somada na lista não é das que ficam "
                                           "sempre fora", arquivo.caminho, sugestao="mande os arquivos um a um"))
            continue
        plano.incluidos.append(arquivo)
    plano.excluidos.extend(agrupadas.values())
    plano.excluidos.sort(key=lambda e: e.caminho)
    _conferir(plano, textos, manifesto, limite_do_pacote, bool(textos.get(MANIFESTO)), dependencias_pelo_portal)
    return plano


def _excluir(plano: Plano, agrupadas: dict[str, Exclusao], arquivo: Arquivo, pasta: Regra | Exclusao | None,
             regra: Regra) -> None:
    if pasta is not None and pasta is regra:
        # a pasta inteira saiu por essa regra: soma na linha da pasta mais alta que a regra tirou
        topo = _pasta_que_casa(arquivo.caminho, regra)
        grupo = agrupadas.setdefault(topo, Exclusao(topo + "/", 0, 0, regra.origem, regra.motivo, regra.padrao, regra.onde))
        grupo.arquivos += arquivo.quantos
        grupo.tamanho += arquivo.tamanho
        return
    plano.excluidos.append(Exclusao(arquivo.caminho, arquivo.quantos, arquivo.tamanho, regra.origem, regra.motivo,
                                    regra.padrao, regra.onde))


def _pasta_que_casa(caminho: str, regra: Regra) -> str:
    partes = caminho.split("/")[:-1]
    for fim in range(1, len(partes) + 1):
        pasta = "/".join(partes[:fim])
        if regra.casa(pasta, True) or (regra.origem == SEGURANCA and regra.casa(pasta.lower(), True)):
            return pasta
    return "/".join(partes)


def _agrupar(agrupadas: dict[str, Exclusao], exclusao: Exclusao, arquivo: Arquivo) -> None:
    chave = exclusao.caminho.rstrip("/")
    grupo = agrupadas.setdefault(chave, Exclusao(exclusao.caminho, 0, 0, exclusao.origem, exclusao.motivo))
    grupo.arquivos += arquivo.quantos
    grupo.tamanho += arquivo.tamanho


def problema_no_caminho(caminho: str) -> str | None:
    if not caminho or caminho.startswith("/") or re.match(r"^[A-Za-z]:", caminho):
        return "caminho absoluto"
    if len(caminho) > LIMITE_DO_CAMINHO:
        return f"mais de {LIMITE_DO_CAMINHO} caracteres"
    for parte in caminho.split("/"):
        if parte in ("", ".", ".."):
            return "tem '..', '.' ou pasta sem nome"
        if _CARACTERES_PROIBIDOS.search(parte):
            return f"o nome {parte!r} tem caractere proibido no Windows"
        if parte.endswith((" ", ".")):
            return f"o nome {parte!r} termina em espaço ou ponto"
        if parte.split(".", 1)[0].lower() in _NOMES_RESERVADOS:
            return f"o nome {parte!r} é reservado no Windows"
    return None


def _modulo_em_arquivos(modulo: str) -> list[str]:
    caminho = modulo.replace(".", "/")
    return [f"{base + '/' if base else ''}{caminho}{fim}" for base in BASES_DO_CODIGO
            for fim in (".py", "/__init__.py")]


def _conferir(plano: Plano, textos: dict[str, str], manifesto: dict[str, Any], limite: int, tem_manifesto: bool,
              pelo_portal: bool = False) -> None:
    incluidos = {a.caminho for a in plano.incluidos}
    excluidos_por_caminho: dict[str, Exclusao] = {}
    for e in plano.excluidos:
        excluidos_por_caminho[e.caminho.rstrip("/")] = e
    if not plano.incluidos:
        plano.pendencias.append(Achado("PACOTE_VAZIO", ERRO, "nenhum arquivo entra no pacote",
                                       sugestao="confira o .gitignore, o .deployignore e publicacao.excluir"))
        return
    if not tem_manifesto or MANIFESTO not in incluidos:
        plano.pendencias.append(Achado("PACOTE_SEM_MANIFESTO", ERRO, f"o pacote não tem o {MANIFESTO} na raiz",
                                       MANIFESTO, sugestao="crie com portal-automacoes nova ou escolha a pasta raiz do "
                                       "projeto (a que tem o automation.yaml)"))
    total = plano.tamanho_incluido
    if total > limite:
        plano.pendencias.append(Achado("PACOTE_GRANDE", ERRO, f"o pacote soma {_tamanho(total)}, acima do limite de "
                                       f"{_tamanho(limite)}", sugestao="veja os maiores arquivos e tire o que não precisa "
                                       "ir para as máquinas (publicacao.excluir ou .deployignore)"))
    if len(plano.incluidos) > LIMITE_DE_ARQUIVOS:
        plano.pendencias.append(Achado("PACOTE_COM_MUITOS_ARQUIVOS", ERRO, f"{len(plano.incluidos)} arquivos no pacote "
                                       f"(limite {LIMITE_DE_ARQUIVOS})", sugestao="tire ambientes, dados e saídas do "
                                       "pacote"))
    for arquivo in plano.incluidos:
        if arquivo.tamanho > LIMITE_DO_ARQUIVO_NO_PORTAL:
            plano.pendencias.append(Achado("ARQUIVO_GRANDE_DEMAIS", ERRO, f"{_tamanho(arquivo.tamanho)} num arquivo só; "
                                           f"o Portal aceita até {_tamanho(LIMITE_DO_ARQUIVO_NO_PORTAL)} por arquivo",
                                           arquivo.caminho, sugestao="tire o arquivo do pacote (publicacao.excluir ou "
                                           ".deployignore) e deixe a automação buscá-lo onde ele já está"))
        elif arquivo.tamanho > LIMITE_DO_ARQUIVO:
            plano.pendencias.append(Achado("ARQUIVO_GRANDE", AVISO, f"{_tamanho(arquivo.tamanho)} vão para todas as "
                                           "máquinas a cada versão", arquivo.caminho, sugestao="se não é necessário "
                                           "para rodar, tire com publicacao.excluir ou .deployignore"))
    for exclusao in plano.sensiveis:
        plano.pendencias.append(Achado("ARQUIVO_SENSIVEL", AVISO, f"{exclusao.motivo}: ficou fora do pacote",
                                       exclusao.caminho, sugestao="não precisa fazer nada para publicar; se ele está "
                                       "no Git, tire-o de lá e troque as senhas que estavam nele"))
    # O que o manifesto manda rodar precisa estar no pacote.
    referencias: list[tuple[str, str]] = []
    entrada = manifesto.get("entrypoint") if isinstance(manifesto.get("entrypoint"), dict) else {}
    if entrada.get("type") in ("python-module", "python-function") and isinstance(entrada.get("module"), str):
        referencias.append((entrada["module"], "a entrada (entrypoint.module)"))
    testes = manifesto.get("testes") if isinstance(manifesto.get("testes"), dict) else {}
    for teste in testes.get("prontidao") or []:
        if isinstance(teste, dict) and isinstance(teste.get("funcao"), str) and ":" in teste["funcao"]:
            referencias.append((teste["funcao"].split(":", 1)[0], f"o teste de prontidão {teste.get('chave')!r}"))
    for modulo, quem in referencias:
        possiveis = _modulo_em_arquivos(modulo)
        if any(p in incluidos for p in possiveis):
            continue
        motivo = next((_motivo_de(p, excluidos_por_caminho) for p in possiveis if _motivo_de(p, excluidos_por_caminho)),
                      None)
        if motivo is not None:
            plano.pendencias.append(Achado("CODIGO_FORA_DO_PACOTE", ERRO, f"{quem} está em {modulo}, que fica fora do "
                                           f"pacote ({motivo})", MANIFESTO, sugestao="acrescente o arquivo em "
                                           "publicacao.incluir ou mude a regra que o tira"))
    if entrada.get("type") in TIPOS_INSTALADOS_EM_PYTHON:
        _conferir_python(plano, textos, incluidos, pelo_portal)
    for nome in ("pyproject.toml", "requirements.txt", ".python-version"):
        e = excluidos_por_caminho.get(nome)
        if nome in textos or e is not None:
            if e is not None and nome not in incluidos:
                plano.pendencias.append(Achado("DEPENDENCIAS_FORA_DO_PACOTE", ERRO, f"o {nome} fica fora do pacote "
                                               f"({e.motivo}): a máquina não saberia o que instalar", nome,
                                               sugestao="acrescente-o em publicacao.incluir"))


# O mesmo formato que o Agent aceita (AmbientesPython.DependenciaFixada): versão exata e hash de cada wheel.
_DEPENDENCIA_FIXADA = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9,._-]+\])?\s*==\s*[A-Za-z0-9][A-Za-z0-9.!+_-]*"
    r"(?:\s*;[A-Za-z0-9 ._()'<>=!\"\t-]+)?(?:\s+--hash=sha256:[a-fA-F0-9]{64})+$")
_VERSAO_EXATA = re.compile(r"^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$")


def dependencias_fixadas(texto: str) -> tuple[list[tuple[str, str, set[str]]], list[tuple[int, str]]]:
    """As linhas do requirements.txt como a máquina lê: ``(nome, versão, hashes)`` e as linhas fora do formato.
    Continuações com ``\\`` viram uma linha só, como no pip."""
    juntas: list[tuple[int, str]] = []
    atual, inicio = "", 0
    for numero, linha in enumerate(texto.splitlines(), 1):
        limpa = linha.split(" #", 1)[0].rstrip() if not linha.lstrip().startswith("#") else ""
        if not atual:
            inicio = numero
        if limpa.endswith("\\"):
            atual += limpa[:-1] + " "
            continue
        atual += limpa
        if atual.strip():
            juntas.append((inicio, " ".join(atual.split())))
        atual = ""
    boas, ruins = [], []
    for numero, linha in juntas:
        if not _DEPENDENCIA_FIXADA.match(linha):
            ruins.append((numero, linha))
            continue
        nome, resto = linha.split("==", 1)
        nome = re.sub(r"\[.*\]", "", nome).strip()
        versao = re.split(r"[\s;]", resto.strip(), maxsplit=1)[0]
        boas.append((_normalizar(nome), versao, set(re.findall(r"--hash=sha256:([a-fA-F0-9]{64})", linha))))
    return boas, ruins


def _normalizar(nome: str) -> str:
    return re.sub(r"[-_.]+", "_", nome).lower()


def _conferir_python(plano: Plano, textos: dict[str, str], incluidos: set[str], pelo_portal: bool = False) -> None:
    """O que a assinatura e o Agent exigem de uma automação Python instalada: a versão exata do Python e, se houver
    dependências, cada uma travada com hash e a wheel dela no pacote (a máquina instala sem internet). Quando o Portal
    busca as wheels (``pelo_portal``), basta a versão exata de cada uma: o hash e a wheel ele acrescenta."""
    versao = (textos.get(".python-version") or "").strip().splitlines()[:1]
    versao_lida = versao[0].strip() if versao else ""
    if ".python-version" not in incluidos or not _VERSAO_EXATA.match(versao_lida):
        plano.pendencias.append(Achado("PYTHON_SEM_VERSAO_EXATA", ERRO, "a máquina instala o Python exato do "
                                       f".python-version, e ele diz {versao_lida or 'nada'!r}", ".python-version",
                                       sugestao="escreva a versão completa de um Python publicado no Portal "
                                       "(ex.: 3.12.10)"))
    texto = textos.get("requirements.txt")
    if texto is None or "requirements.txt" not in incluidos:
        return
    if pelo_portal:
        from .dependencias import ler

        for numero, linha in ler(texto)[1][:5]:
            plano.pendencias.append(Achado("DEPENDENCIA_SEM_VERSAO_EXATA", ERRO, f"a linha {linha[:80]!r} não fixa uma "
                                           "versão exata (nome==versão)", "requirements.txt", numero,
                                           sugestao="escreva só nome==versão (ex.: pyyaml==6.0.3); o Portal busca a "
                                           "wheel e o hash ao publicar"))
        return
    boas, ruins = dependencias_fixadas(texto)
    for numero, linha in ruins[:5]:
        plano.pendencias.append(Achado("DEPENDENCIA_SEM_HASH", ERRO, f"a linha {linha[:80]!r} não tem versão exata (==) "
                                       "e hash: a máquina instala só o que está travado", "requirements.txt", numero,
                                       sugestao="gere com pip-compile --generate-hashes (ou uv pip compile "
                                       "--generate-hashes); publicando pelo Portal basta nome==versão"))
    if not boas:
        return
    wheels = {PurePosixPath(c).name for c in incluidos if c.startswith(PASTA_DAS_WHEELS + "/") and c.endswith(".whl")}
    presentes = {(_normalizar(w.split("-")[0]), w.split("-")[1]) for w in wheels if w.count("-") >= 4}
    faltam = [f"{nome}=={versao}" for nome, versao, _ in boas if (nome, versao) not in presentes]
    if faltam:
        mais = f" e mais {len(faltam) - 3}" if len(faltam) > 3 else ""
        plano.pendencias.append(Achado("DEPENDENCIAS_SEM_WHEELS", ERRO, f"falta a wheel de {', '.join(faltam[:3])}{mais} "
                                       f"em {PASTA_DAS_WHEELS}/: a máquina instala sem internet, só do pacote",
                                       "requirements.txt", sugestao="publique pelo Portal (GitHub ou pasta), que "
                                       "busca as wheels; ou rode pip download -r requirements.txt --only-binary=:all: "
                                       "--platform win_amd64 -d wheels e inclua a pasta wheels/ no pacote"))


def conferir_wheels(arquivos: Iterable[dict[str, Any]], requirements: str | None) -> list[Achado]:
    """Depois de montar (com o hash de cada arquivo): cada wheel tem o hash que o requirements.txt trava."""
    if not requirements:
        return []
    boas, _ = dependencias_fixadas(requirements)
    travadas = {(nome, versao): hashes for nome, versao, hashes in boas}
    achados = []
    for arquivo in arquivos:
        nome = PurePosixPath(arquivo["caminho"]).name
        if not (arquivo["caminho"].startswith(PASTA_DAS_WHEELS + "/") and nome.endswith(".whl") and nome.count("-") >= 4):
            continue
        chave = (_normalizar(nome.split("-")[0]), nome.split("-")[1])
        if chave in travadas and arquivo["sha256"] not in travadas[chave]:
            achados.append(Achado("WHEEL_COM_HASH_DIFERENTE", ERRO, f"o hash de {nome} não é o que o requirements.txt "
                                  "trava: a máquina recusaria instalar", arquivo["caminho"],
                                  sugestao="gere o requirements.txt de novo a partir destas wheels (ou baixe as wheels "
                                  "de novo)"))
    return achados


def _motivo_de(caminho: str, excluidos: dict[str, Exclusao]) -> str | None:
    partes = caminho.split("/")
    for fim in range(len(partes), 0, -1):
        e = excluidos.get("/".join(partes[:fim]))
        if e is not None:
            return f"{e.motivo}; regra {e.regra}" if e.regra else e.motivo
    return None


def _tamanho(n: int) -> str:
    for unidade in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            return f"{n:.0f} {unidade}" if unidade == "B" else f"{n:.1f} {unidade}".replace(".", ",")
        n /= 1024
    return f"{n} B"


# -- leitura de uma pasta -------------------------------------------------------------------------------------------
def listar(pasta: Path | str) -> tuple[list[Arquivo], dict[str, str], list[Achado]]:
    """Os arquivos da pasta (sem seguir atalhos) e o texto dos arquivos de regra. Pastas que nunca entram (Git,
    ambientes, caches) não são abertas uma a uma: entram somadas, para o relatório mostrar o tamanho delas."""
    raiz = Path(pasta).resolve()
    arquivos: list[Arquivo] = []
    textos: dict[str, str] = {}
    avisos: list[Achado] = []
    pilha = [("", raiz)]
    while pilha:
        relativo, atual = pilha.pop()
        try:
            entradas = sorted(os.scandir(atual), key=lambda e: e.name)
        except OSError as exc:
            avisos.append(Achado("PASTA_ILEGIVEL", AVISO, f"não deu para ler a pasta: {exc.strerror or exc}",
                                 relativo or ".", sugestao="confira as permissões"))
            continue
        nomes = {e.name for e in entradas}
        for entrada in entradas:
            caminho = f"{relativo}/{entrada.name}" if relativo else entrada.name
            try:
                if entrada.is_symlink() or _e_juncao(entrada):
                    avisos.append(Achado("ATALHO_IGNORADO", AVISO, "atalho (link) não entra no pacote", caminho,
                                         sugestao="copie o conteúdo para dentro do projeto se ele for necessário"))
                    continue
                if entrada.is_dir(follow_symlinks=False):
                    pyvenv = (Path(entrada.path) / "pyvenv.cfg").is_file()
                    if entrada.name in PASTAS_SEMPRE_FORA or entrada.name in (".git", ".hg", ".svn") or pyvenv:
                        quantos, tamanho = _somar(Path(entrada.path))
                        # Um arquivo só, com a soma, para o relatório; o caminho fica sob a pasta para as regras.
                        marcador = f"{caminho}/pyvenv.cfg" if pyvenv else f"{caminho}/…"
                        arquivos.append(Arquivo(marcador, tamanho, max(quantos, 1)))
                        continue
                    pilha.append((caminho, Path(entrada.path)))
                elif entrada.is_file(follow_symlinks=False):
                    tamanho = entrada.stat(follow_symlinks=False).st_size
                    arquivos.append(Arquivo(caminho, tamanho))
                    if (entrada.name in ARQUIVOS_DE_REGRA or caminho in TEXTOS_DA_RAIZ) and tamanho <= 1024 * 1024:
                        textos[caminho] = Path(entrada.path).read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                avisos.append(Achado("ARQUIVO_ILEGIVEL", AVISO, f"não deu para ler: {exc.strerror or exc}", caminho))
        del nomes
    return arquivos, textos, avisos


def _e_juncao(entrada: os.DirEntry[str]) -> bool:
    try:
        atributos = entrada.stat(follow_symlinks=False)
    except OSError:
        return False
    return bool(getattr(atributos, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _somar(pasta: Path) -> tuple[int, int]:
    quantos = tamanho = 0
    pilha = [pasta]
    while pilha:
        atual = pilha.pop()
        try:
            with os.scandir(atual) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            pilha.append(Path(e.path))
                        elif e.is_file(follow_symlinks=False):
                            quantos += 1
                            tamanho += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return quantos, tamanho


def planejar(pasta: Path | str, *, limite_do_pacote: int = LIMITE_DO_PACOTE,
             dependencias_pelo_portal: bool = False) -> Plano:
    """Lista a pasta e decide o que entra (o relatório antes de publicar)."""
    arquivos, textos, avisos = listar(pasta)
    plano = decidir(arquivos, textos, limite_do_pacote=limite_do_pacote,
                    dependencias_pelo_portal=dependencias_pelo_portal)
    plano.pendencias[:0] = avisos
    return plano


# -- montagem do pacote ---------------------------------------------------------------------------------------------
@dataclass
class Pacote:
    caminho: Path
    sha256: str
    tamanho: int
    arquivos: list[dict[str, Any]]  # caminho, tamanho, sha256
    conteudo_sha256: str

    def manifesto_de_publicacao(self, plano: Plano, origem: dict[str, Any] | None = None) -> dict[str, Any]:
        """O manifesto de publicação: o que há no pacote, de onde veio e com que regras."""
        from ._versao import VERSAO

        return {
            "formato": FORMATO,
            "automacao": plano.automacao,
            "origem": origem or {},
            "regras": VERSAO_DAS_REGRAS,
            "pacote": {"sha256": self.sha256, "tamanho": self.tamanho, "arquivos": len(self.arquivos)},
            "conteudo_sha256": self.conteudo_sha256,
            "arquivos": self.arquivos,
            "excluidos": {"arquivos": plano.arquivos_excluidos, "tamanho": plano.tamanho_excluido,
                          "motivos": [{k: g[k] for k in ("origem", "motivo", "arquivos", "tamanho")}
                                      for g in plano.motivos()]},
            "gerado_por": f"portal-automacoes-sdk {VERSAO}",
        }


# Gerado pelo Portal ao publicar (Fase 4, 10/12/2026): o ``automation.yaml`` já interpretado, em JSON. O Agent da
# máquina não lê YAML; lê daqui ``configuracao``, ``schema_version`` e ``testes``. Entra no pacote como qualquer
# arquivo (com hash no manifesto assinado); o que o projeto trouxer com este nome é trocado pelo gerado.
DESCRICAO_DA_AUTOMACAO = ".portal/automacao.json"


def _valor_json(valor: Any) -> str:
    """Data do YAML (``2026-01-31`` sem aspas) vira o texto ISO; o resto que o JSON não tem é recusado."""
    from datetime import date

    if isinstance(valor, date):
        return valor.isoformat()
    raise TypeError(f"valor sem forma em JSON no automation.yaml: {type(valor).__name__}")


def descricao_da_automacao(manifesto: dict[str, Any]) -> bytes:
    """O manifesto interpretado em JSON UTF-8 determinístico: o mesmo ``automation.yaml`` dá os mesmos bytes."""
    return json.dumps(manifesto, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      default=_valor_json).encode("utf-8")


def com_descricao(plano: Plano, ler: Callable[[str], Any] | Path | str,
                  manifesto: dict[str, Any]) -> tuple[Callable[[str], Any], list[Achado]]:
    """Põe no plano o ``.portal/automacao.json`` gerado do ``manifesto`` e devolve como abrir cada arquivo para o
    ``montar`` (o gerado vem da memória, o resto de ``ler``) e o aviso, se o projeto trazia um próprio."""
    import io

    conteudo = descricao_da_automacao(manifesto)
    alvo = DESCRICAO_DA_AUTOMACAO.lower()
    trazidos = [a for a in plano.incluidos if a.caminho.lower() == alvo]
    plano.incluidos = [a for a in plano.incluidos if a.caminho.lower() != alvo]
    plano.incluidos.append(Arquivo(DESCRICAO_DA_AUTOMACAO, len(conteudo)))
    if isinstance(ler, (str, Path)):
        raiz = Path(ler)
        resto: Callable[[str], Any] = lambda c: open(raiz / c, "rb")  # noqa: E731
    else:
        resto = ler

    def abrir(caminho: str) -> Any:
        return io.BytesIO(conteudo) if caminho == DESCRICAO_DA_AUTOMACAO else resto(caminho)

    avisos = [Achado("DESCRICAO_SUBSTITUIDA", AVISO, f"o {trazidos[0].caminho} do projeto foi trocado pelo que o "
                     "Portal gera do automation.yaml", trazidos[0].caminho,
                     sugestao="tire o arquivo do projeto: o Portal gera a descrição da automação ao publicar")
              ] if trazidos else []
    return abrir, avisos


def conteudo_sha256(arquivos: Iterable[dict[str, Any]]) -> str:
    """Identidade do conteúdo: a lista ordenada de caminho, tamanho e hash de cada arquivo."""
    linhas = sorted(f"{a['caminho']}\t{a['tamanho']}\t{a['sha256']}" for a in arquivos)
    return hashlib.sha256("\n".join(linhas).encode("utf-8")).hexdigest()


def montar(plano: Plano, ler: Callable[[str], Any] | Path | str, destino: Path | str) -> Pacote:
    """Monta o ZIP com o que o plano deixou entrar. ``ler`` é a pasta do projeto ou uma função que abre cada arquivo
    pelo caminho relativo (o Portal lê do que foi enviado). Confere o tamanho de cada arquivo contra o plano."""
    if not plano.ok:
        raise PacoteInvalido("o plano tem pendências que impedem publicar")
    if isinstance(ler, (str, Path)):
        raiz = Path(ler)
        abrir: Callable[[str], Any] = lambda c: open(raiz / c, "rb")  # noqa: E731
    else:
        abrir = ler
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    registros: list[dict[str, Any]] = []
    with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for arquivo in sorted(plano.incluidos, key=lambda a: a.caminho):
            info = zipfile.ZipInfo(arquivo.caminho, date_time=DATA_FIXA)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 0
            resumo = hashlib.sha256()
            tamanho = 0
            with abrir(arquivo.caminho) as origem, zf.open(info, "w", force_zip64=arquivo.tamanho > 2**31) as saida:
                while bloco := origem.read(1024 * 1024):
                    tamanho += len(bloco)
                    if tamanho > arquivo.tamanho:
                        break
                    resumo.update(bloco)
                    saida.write(bloco)
            if tamanho != arquivo.tamanho:
                raise PacoteInvalido(f"{arquivo.caminho} mudou durante o empacotamento (tamanho diferente do relatório)")
            registros.append({"caminho": arquivo.caminho, "tamanho": tamanho, "sha256": resumo.hexdigest()})
    return Pacote(destino, _sha256_do_arquivo(destino), destino.stat().st_size, registros, conteudo_sha256(registros))


def _sha256_do_arquivo(caminho: Path) -> str:
    resumo = hashlib.sha256()
    with open(caminho, "rb") as f:
        while bloco := f.read(1024 * 1024):
            resumo.update(bloco)
    return resumo.hexdigest()


def procurar_segredos(plano: Plano, abrir: Callable[[str], Any] | Path | str) -> list[Achado]:
    """Procura chaves e tokens em formatos conhecidos nos arquivos que entram (os que o validador não lê também)."""
    if isinstance(abrir, (str, Path)):
        raiz = Path(abrir)
        abrir = lambda c: open(raiz / c, "rb")  # noqa: E731
    achados = []
    for arquivo in plano.incluidos:
        if arquivo.tamanho > LIMITE_DA_VARREDURA:
            continue
        with abrir(arquivo.caminho) as f:
            conteudo = f.read(LIMITE_DA_VARREDURA + 1)
        for numero, linha in enumerate(conteudo.splitlines(), 1):
            m = _SEGREDO_CONHECIDO.search(linha)
            if m:
                valor = m.group(1).decode("ascii", "replace")
                achados.append(Achado("SEGREDO_NO_PACOTE", ERRO, f"parece uma chave ou token ({valor[:6]}…) num arquivo "
                                      "que iria para as máquinas", arquivo.caminho, numero,
                                      sugestao="tire do arquivo, guarde no cofre do Portal (a.segredo) e troque a chave "
                                      "se ela já foi para o Git"))
                break
    return achados


def juntar_pendencias(plano: Plano, validacao: Iterable[Achado] = ()) -> list[Achado]:
    """Pendências do pacote e do validador, sem repetir o mesmo segredo apontado pelos dois."""
    validacao = list(validacao)
    do_validador = {(a.arquivo, a.linha) for a in validacao if a.codigo == "SEGREDO_NO_CODIGO"}
    proprias = [p for p in plano.pendencias if not (p.codigo == "SEGREDO_NO_PACOTE" and (p.arquivo, p.linha) in do_validador)]
    return sorted([*validacao, *proprias], key=lambda a: (a.gravidade != ERRO, a.arquivo or "", a.linha or 0, a.codigo))


# -- comando --------------------------------------------------------------------------------------------------------
def formatar(plano: Plano, pacote: Pacote | None = None, validacao: Iterable[Achado] = ()) -> str:
    pendencias = juntar_pendencias(plano, validacao)
    erros = [p for p in pendencias if p.gravidade == ERRO]
    linhas = []
    nome = plano.automacao.get("id") or "(sem automation.yaml)"
    versao = plano.automacao.get("version")
    linhas.append(f"Pacote de {nome}{f' {versao}' if versao else ''}")
    linhas.append(f"  Entram:  {len(plano.incluidos)} arquivo(s), {_tamanho(plano.tamanho_incluido)}")
    linhas.append(f"  Ficam fora: {plano.arquivos_excluidos} arquivo(s), {_tamanho(plano.tamanho_excluido)}")
    if plano.incluidos:
        linhas.append("  Maiores arquivos:")
        linhas += [f"    {_tamanho(a.tamanho):>9}  {a.caminho}" for a in plano.maiores(5)]
    if plano.excluidos:
        linhas.append("  Por que ficam fora:")
        for g in plano.motivos()[:10]:
            exemplos = ", ".join(g["exemplos"][:3])
            linhas.append(f"    {_tamanho(g['tamanho']):>9}  {g['arquivos']:>6} arq.  {g['motivo']} ({exemplos})")
    if plano.trazidos_de_volta:
        linhas.append(f"  Trazidos de volta por publicacao.incluir: {', '.join(sorted(plano.trazidos_de_volta))}")
    if pendencias:
        linhas.append("  Pendências:")
        for p in pendencias:
            onde = f" [{p.onde}]" if p.onde else ""
            linhas.append(f"    {p.gravidade.upper():5} {p.codigo}{onde}: {p.mensagem}")
            if p.sugestao:
                linhas.append(f"          como resolver: {p.sugestao}")
    if pacote is not None:
        linhas.append(f"  Pacote: {pacote.caminho} ({_tamanho(pacote.tamanho)}, sha256 {pacote.sha256[:16]}…)")
    linhas.append("Pode publicar." if not erros else f"Não dá para publicar: {len(erros)} erro(s).")
    return "\n".join(linhas)


def main(pasta: str = ".", saida: str | None = None, em_json: bool = False, validar: bool = True) -> int:
    raiz = Path(pasta).resolve()
    plano = planejar(raiz)
    plano.pendencias += procurar_segredos(plano, raiz) if plano.incluidos else []
    validacao: list[Achado] = []
    if validar and (raiz / MANIFESTO).is_file():
        from .conformidade import validar as validar_projeto

        validacao = validar_projeto(raiz).achados
    pendencias = juntar_pendencias(plano, validacao)
    pode = not any(p.gravidade == ERRO for p in pendencias)
    pacote = montar(plano, raiz, saida) if saida and pode else None
    if em_json:
        dados = plano.como_dict()
        dados["pendencias"] = [_achado(p) for p in pendencias]
        dados["ok"] = pode
        if pacote is not None:
            dados["pacote"] = pacote.manifesto_de_publicacao(plano, {"tipo": "pasta"})
        print(json.dumps(dados, ensure_ascii=False, indent=2))
    else:
        print(formatar(plano, pacote, validacao))
    return 0 if pode else 1
