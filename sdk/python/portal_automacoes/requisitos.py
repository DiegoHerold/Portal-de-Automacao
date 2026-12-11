"""O que uma automação precisa para rodar numa máquina, lido do projeto (0.12.0; Agent 0.5.0; 0.13.0: ambiente,
persistência e manutenção do automation.yaml 1.3).

O Portal roda esta análise ao importar uma automação (do GitHub ou de uma pasta) e mostra a tabela de requisitos antes de
publicar; o validador usa a mesma leitura. Nada aqui executa o código: só lê o ``automation.yaml``, o código Python (pela
árvore sintática), os arquivos de exemplo de ambiente (``.env.example`` e parecidos) e as versões.

Cada requisito vem com a origem (arquivo e linha, ``.env.example`` ou ``automation.yaml``). Nada é inventado: o que não
tem evidência não entra, e o que não dá para saber (se uma variável é obrigatória, por exemplo) fica como
``obrigatorio: None`` para a pessoa decidir.

Variáveis de ambiente: na máquina não existe ``.env``. O Portal guarda os valores no cofre (num segredo da automação,
com os campos sensíveis ocultos) e o Agent entrega cada uma ao processo como variável de ambiente, na execução e nos
testes de prontidão. Os nomes vêm daqui; a pessoa só informa os valores. No 1.3 o ``automation.yaml`` declara cada
variável em ``ambiente`` (tipo, padrão, validação, escopo e de que segredo vem) e o que fica entre execuções em
``persistencia``; a análise mostra o declarado ao lado do que o código faz, e a divergência quando não batem.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .conformidade.projeto import LeituraDoCodigo, Projeto, ler, ler_codigo
from .conformidade.regras import codigo_da_automacao

# O que a plataforma entrega ou o Windows já tem: nunca é requisito da automação.
_DA_PLATAFORMA = re.compile(r"^(PORTAL_|AUTOMATION_|PYTHON|PIP_|VIRTUAL_ENV$)")
_DO_WINDOWS = frozenset({
    "PATH", "PATHEXT", "TEMP", "TMP", "TMPDIR", "USERPROFILE", "USERNAME", "USERDOMAIN", "COMPUTERNAME", "APPDATA",
    "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "SYSTEMROOT", "WINDIR", "HOMEDRIVE", "HOMEPATH",
    "HOME", "COMSPEC", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "PUBLIC", "SESSIONNAME", "LANG", "TZ",
})
_SENSIVEL = re.compile(r"(PASSWORD|PASSWD|PWD|SENHA|SECRET|SEGREDO|TOKEN|API_?KEY|PRIVATE|CREDENTIAL|CREDENCIAL|_KEY$|^KEY$|"
                       r"CLIENT_SECRET|CONNECTION_STRING|CONN_STR|_PASS$|^PASS$)", re.IGNORECASE)
_NOME_DE_VARIAVEL = re.compile(r"^[A-Z][A-Z0-9_]{1,79}$")
_ARQUIVOS_DE_EXEMPLO = (".env.example", ".env.exemplo", ".env.sample", ".env.template", "env.example", "exemplo.env",
                        "example.env")
_LINHA_DO_EXEMPLO = re.compile(r"^\s*(#\s*)?(export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")
_PALAVRAS_DE_OBRIGATORIO = re.compile(r"\b(obrigat[oó]ri[oa]|required|necess[aá]ri[oa])\b", re.IGNORECASE)
_PALAVRAS_DE_OPCIONAL = re.compile(r"(\bopcional|\boptional|\bs[oó] (para|se|com|quando|em|no|na)\b|\bonly (for|if|when)\b|desenvolvimento|\bdev\b|"
                                   r"n[aã]o [eé] usad|not used|\bvazio\b)", re.IGNORECASE)
_CABECALHO_DE_SECAO = re.compile(r"^#\s*[-=*#]{2,}\s*(.*?)\s*[-=*#]*\s*$")
_GRAVACOES = frozenset({"mkdir", "write_text", "write_bytes", "makedirs", "connect", "touch", "copy", "copy2", "copyfile",
                        "move", "rename", "replace", "to_excel", "to_csv", "save", "dump"})
MAXIMO_DE_ORIGENS = 5
# Import -> tecnologia: código que abre banco guarda dados entre execuções (persistencia no automation.yaml).
BIBLIOTECAS_DE_BANCO = {
    "sqlite3": "sqlite", "aiosqlite": "sqlite", "psycopg": "postgresql", "psycopg2": "postgresql",
    "asyncpg": "postgresql", "pymysql": "mysql", "MySQLdb": "mysql", "mysql": "mysql", "mariadb": "mariadb",
    "pyodbc": "odbc", "pymssql": "sqlserver", "sqlalchemy": "sqlalchemy",
}


@dataclass
class Origem:
    arquivo: str
    linha: int | None
    tipo: str  # codigo | exemplo | manifesto

    def como_dict(self) -> dict[str, Any]:
        return {"arquivo": self.arquivo, "linha": self.linha, "tipo": self.tipo}


@dataclass
class Variavel:
    nome: str
    sensivel: bool
    obrigatorio: bool | None = None  # None: não dá para saber pelo projeto
    descricao: str | None = None
    origens: list[Origem] = field(default_factory=list)
    # O código já preenche a variável a partir de um segredo do Portal (ex.: {"dominio": {"usuario": "DOMINIO_DB_USER"}}),
    # ou a declaração diz (ambiente[].segredo, 1.3): basta o segredo; o valor não é informado de novo como variável.
    fornecida_por: dict[str, str] | None = None
    # Lida num módulo que a entrada (ou os testes de prontidão) alcança pelos imports. False: só em ferramentas de
    # desenvolvimento (CLI, gravação); None: não deu para seguir os imports.
    na_execucao: bool | None = None
    # O que ambiente: do automation.yaml declara (1.3; 0.13.0). declarada=False: só o código ou o exemplo citam.
    declarada: bool = False
    tipo: str | None = None
    padrao: Any = None
    validacao: dict[str, Any] | None = None
    escopo: str | None = None

    @property
    def no_codigo(self) -> bool:
        return any(o.tipo == "codigo" for o in self.origens)

    def como_dict(self) -> dict[str, Any]:
        return {"nome": self.nome, "sensivel": self.sensivel, "obrigatorio": self.obrigatorio, "descricao": self.descricao,
                "no_codigo": self.no_codigo, "fornecida_por": self.fornecida_por, "na_execucao": self.na_execucao,
                "declarada": self.declarada, "tipo": self.tipo, "padrao": self.padrao, "validacao": self.validacao,
                "escopo": self.escopo, "origens": [o.como_dict() for o in self.origens[:MAXIMO_DE_ORIGENS]]}


@dataclass
class SegredoUsado:
    chave: str
    campos: list[str] = field(default_factory=list)
    declarado: bool = False
    obrigatorio: bool | None = None  # declarado: o que o yaml diz (padrão true); só no código: a pessoa decide
    origens: list[Origem] = field(default_factory=list)

    def como_dict(self) -> dict[str, Any]:
        return {"chave": self.chave, "campos": self.campos, "declarado": self.declarado, "obrigatorio": self.obrigatorio,
                "origens": [o.como_dict() for o in self.origens[:MAXIMO_DE_ORIGENS]]}


@dataclass
class Analise:
    """O resultado: listas por tipo e as divergências entre o que o manifesto declara e o que o código faz."""

    variaveis: list[Variavel] = field(default_factory=list)
    segredos: list[SegredoUsado] = field(default_factory=list)
    configuracao: list[dict[str, Any]] = field(default_factory=list)
    programas: list[dict[str, Any]] = field(default_factory=list)
    acessos: list[dict[str, Any]] = field(default_factory=list)
    python: dict[str, Any] = field(default_factory=dict)
    execucao: dict[str, Any] = field(default_factory=dict)
    divergencias: list[dict[str, Any]] = field(default_factory=list)
    # 0.13.0: o bloco persistencia do automation.yaml (ou None) e o que o código abre de banco; as rotinas declaradas.
    persistencia: dict[str, Any] = field(default_factory=lambda: {"declarada": None, "detectada": []})
    manutencao: list[str] = field(default_factory=list)

    def como_dict(self) -> dict[str, Any]:
        return {
            "formato": "biason-requisitos/1",
            "variaveis": [v.como_dict() for v in self.variaveis],
            "segredos": [s.como_dict() for s in self.segredos],
            "configuracao": self.configuracao,
            "programas": self.programas,
            "acessos": self.acessos,
            "python": self.python,
            "execucao": self.execucao,
            "divergencias": self.divergencias,
            "persistencia": self.persistencia,
            "manutencao": self.manutencao,
        }


def analisar(pasta: Path | str) -> Analise:
    """Lê o projeto em ``pasta`` (a do ``automation.yaml``) e devolve o que ele precisa na máquina."""
    projeto = ler(Path(pasta))
    return analisar_lido(projeto, ler_codigo(projeto))


def analisar_lido(projeto: Projeto, codigo: LeituraDoCodigo) -> Analise:
    """O mesmo que ``analisar``, com o projeto já lido (o validador usa a mesma leitura)."""
    analise = Analise()
    manifesto = projeto.manifesto or {}
    _variaveis(projeto, codigo, manifesto, analise)
    _segredos(projeto, codigo, manifesto, analise)
    _configuracao(projeto, codigo, manifesto, analise)
    _maquina(projeto, codigo, manifesto, analise)
    _gravacao_no_codigo(projeto, analise)
    _persistencia(projeto, codigo, manifesto, analise)
    return analise


def variavel_da_plataforma(nome: str) -> bool:
    """Variável que o Agent, o SDK ou o Windows já entregam (nunca é requisito da automação)."""
    return bool(_DA_PLATAFORMA.match(nome)) or nome.upper() in _DO_WINDOWS


def sensivel(nome: str) -> bool:
    return bool(_SENSIVEL.search(nome))


def campo_da_variavel(nome: str) -> str:
    """O campo do segredo que guarda a variável (minúsculas; o cofre só aceita ``[a-z][a-z0-9_]``)."""
    campo = re.sub(r"[^a-z0-9_]", "_", nome.lower()).strip("_")
    return (campo if campo[:1].isalpha() else f"v_{campo}")[:40]


# -- variáveis de ambiente -----------------------------------------------------------------------------------------------

def _variaveis(projeto: Projeto, codigo: LeituraDoCodigo, manifesto: dict[str, Any], analise: Analise) -> None:
    achadas: dict[str, Variavel] = {}

    def achar(nome: str) -> Variavel:
        if nome not in achadas:
            achadas[nome] = Variavel(nome, sensivel(nome))
        return achadas[nome]

    # 1. O que o automation.yaml declara (ambiente:, 1.3): vale o que está escrito.
    for indice, declarada in enumerate(manifesto.get("ambiente") or []):
        if isinstance(declarada, dict) and isinstance(declarada.get("nome"), str):
            variavel = achar(declarada["nome"])
            variavel.declarada = True
            variavel.obrigatorio = bool(declarada.get("obrigatorio", True))
            variavel.sensivel = bool(declarada.get("sensivel", variavel.sensivel))
            variavel.descricao = declarada.get("descricao") or variavel.descricao
            variavel.tipo = declarada.get("tipo") or "texto"
            variavel.padrao = declarada.get("padrao")
            variavel.validacao = declarada.get("validacao") if isinstance(declarada.get("validacao"), dict) else None
            variavel.escopo = declarada.get("escopo") or "geral"
            segredo = declarada.get("segredo")
            if isinstance(segredo, dict) and segredo.get("chave") and segredo.get("campo"):
                variavel.fornecida_por = {"segredo": str(segredo["chave"]), "campo": str(segredo["campo"])}
            variavel.origens.append(Origem("automation.yaml", projeto.linha("ambiente", indice), "manifesto"))

    # 2. O que o código lê (os.environ["X"], os.environ.get("X"), os.getenv("X")).
    lidas_com_colchete = _lidas_com_colchete(projeto)
    alcancados = alcancaveis(projeto)
    na_execucao: dict[str, bool] = {}
    for arquivo, linha, nome in codigo.ambiente:
        if variavel_da_plataforma(nome) or not _NOME_DE_VARIAVEL.match(nome) or not codigo_da_automacao(arquivo, projeto):
            continue
        variavel = achar(nome)
        variavel.origens.append(Origem(projeto.relativo(arquivo), linha, "codigo"))
        roda = alcancados is None or arquivo.resolve() in alcancados
        na_execucao[nome] = na_execucao.get(nome, False) or roda
        if (projeto.relativo(arquivo), linha, nome) in lidas_com_colchete and variavel.obrigatorio is None and roda:
            variavel.obrigatorio = True  # os.environ["X"] sem valor quebra na execução: é obrigatória

    # 3. Os arquivos de exemplo (.env.example): o nome, a descrição (o comentário de cima) e se parece obrigatória.
    exemplos: set[str] = set()
    for nome_do_arquivo in _ARQUIVOS_DE_EXEMPLO:
        arquivo = projeto.pasta / nome_do_arquivo
        if not arquivo.is_file():
            continue
        comentario: list[str] = []
        secao = ""  # "# ---- OpenAdapt: não é usado no fluxo ----" vale para as variáveis de baixo
        for numero, linha in enumerate(arquivo.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            texto = linha.strip()
            cabecalho = _CABECALHO_DE_SECAO.match(texto)
            if cabecalho:
                secao, comentario = cabecalho.group(1), []
                continue
            achado = _LINHA_DO_EXEMPLO.match(linha)
            if achado and _NOME_DE_VARIAVEL.match(achado.group(3)) and not variavel_da_plataforma(achado.group(3)):
                nome = achado.group(3)
                exemplos.add(nome)
                variavel = achar(nome)
                variavel.origens.append(Origem(nome_do_arquivo, numero, "exemplo"))
                descricao = " ".join(comentario).strip() or None
                if descricao and not variavel.descricao:
                    variavel.descricao = descricao[:300]
                contexto = f"{secao} {descricao or ''}".strip()
                if contexto and _PALAVRAS_DE_OPCIONAL.search(contexto):
                    if variavel.obrigatorio is not True or not any(o.tipo == "manifesto" for o in variavel.origens):
                        variavel.obrigatorio = False  # o próprio projeto diz que é opcional (só se..., não é usado)
                elif variavel.obrigatorio is None and contexto and _PALAVRAS_DE_OBRIGATORIO.search(contexto):
                    variavel.obrigatorio = True
                if achado.group(1) and variavel.obrigatorio is None:
                    variavel.obrigatorio = False  # comentada no exemplo: opcional
                comentario = []
            elif texto.startswith("#"):
                comentario.append(texto.lstrip("#").strip())
            elif not texto:
                comentario = []

    # 4. Nomes de variável escritos no código como texto (ex.: usuario_env = "DOMINIO_DB_USER", lido depois com
    # os.environ.get(self.usuario_env)): só os que o exemplo também lista ou o ambiente: declara, para não confundir
    # com outros textos.
    for arquivo, linha, texto in codigo.textos:
        if ((texto in exemplos or (texto in achadas and achadas[texto].declarada)) and texto in achadas
                and codigo_da_automacao(arquivo, projeto)
                and not any(o.tipo == "codigo" for o in achadas[texto].origens)):
            achadas[texto].origens.append(Origem(projeto.relativo(arquivo), linha, "codigo"))
            na_execucao[texto] = na_execucao.get(texto, False) or alcancados is None or arquivo.resolve() in alcancados

    # 5. O mapa "segredo do Portal -> variáveis" no código: {"dominio": {"usuario": "DOMINIO_DB_USER", ...}} num arquivo
    # que pede segredos. A variável vem do segredo; o segredo entra na lista (com os campos) em _segredos.
    for chave, campo, nome, arquivo, linha in _mapas_de_segredo(projeto):
        variavel = achar(nome)
        variavel.fornecida_por = variavel.fornecida_por or {"segredo": chave, "campo": campo}
        if not any(o.tipo == "codigo" for o in variavel.origens):
            variavel.origens.append(Origem(arquivo, linha, "codigo"))

    for variavel in achadas.values():
        if variavel.fornecida_por is not None:
            variavel.na_execucao = True if alcancados is None else None
        elif alcancados is not None and variavel.no_codigo:
            variavel.na_execucao = na_execucao.get(variavel.nome, False)
            if not variavel.na_execucao and variavel.obrigatorio is None:
                variavel.obrigatorio = False  # só em ferramentas de desenvolvimento
    analise.variaveis = sorted(achadas.values(), key=lambda v: (v.fornecida_por is not None, v.na_execucao is False,
                                                                 not v.no_codigo, v.nome))
    for variavel in analise.variaveis:
        if variavel.sensivel and variavel.no_codigo and variavel.fornecida_por is None:
            analise.divergencias.append({
                "codigo": "CREDENCIAL_EM_VARIAVEL", "gravidade": "aviso", "nome": variavel.nome,
                "mensagem": f"a credencial vem da variável {variavel.nome}: o Portal guarda o valor no cofre e o Agent "
                            "entrega ao processo; o ideal é ler com a.segredo()"})
        if variavel.na_execucao is False:
            analise.divergencias.append({
                "codigo": "VARIAVEL_FORA_DA_EXECUCAO", "gravidade": "info", "nome": variavel.nome,
                "mensagem": f"{variavel.nome} só é lida em módulos que a entrada não importa (ferramentas de "
                            "desenvolvimento): a máquina não precisa dela"})
        if not variavel.no_codigo and all(o.tipo == "exemplo" for o in variavel.origens):
            analise.divergencias.append({
                "codigo": "VARIAVEL_SO_NO_EXEMPLO", "gravidade": "info", "nome": variavel.nome,
                "mensagem": f"{variavel.nome} está no {variavel.origens[0].arquivo}, mas o código não a lê com o nome "
                            "escrito: confira se a automação usa"})
        if _declara_ambiente(projeto) and variavel.no_codigo and not variavel.declarada and variavel.na_execucao is not False:
            analise.divergencias.append({
                "codigo": "VARIAVEL_NAO_DECLARADA", "gravidade": "erro" if contrato_13(projeto) else "aviso",
                "nome": variavel.nome,
                "mensagem": f"o código lê a variável {variavel.nome}, que não está em ambiente: do automation.yaml (o "
                            "Portal não a mostra na configuração e o Agent não a entrega)"})
        if variavel.declarada and not variavel.no_codigo:
            analise.divergencias.append({
                "codigo": "VARIAVEL_SEM_USO", "gravidade": "aviso", "nome": variavel.nome,
                "mensagem": f"{variavel.nome} está declarada em ambiente: e o código não a lê pelo nome escrito"})


def contrato_13(projeto: Projeto) -> bool:
    return projeto.versao_do_contrato >= (1, 3)


def _declara_ambiente(projeto: Projeto) -> bool:
    """Só compara declaração e código quando o projeto declara ``ambiente`` (ou é 1.3, que exige a lista)."""
    return contrato_13(projeto) or isinstance((projeto.manifesto or {}).get("ambiente"), list)


# -- persistência ----------------------------------------------------------------------------------------------------------

def persistencia_no_codigo(projeto: Projeto, codigo: LeituraDoCodigo) -> list[dict[str, Any]]:
    """``[{tecnologia, arquivo, linha}]``: onde o código da automação importa uma biblioteca de banco (uma vez por
    tecnologia e arquivo)."""
    achadas: list[dict[str, Any]] = []
    vistas: set[tuple[str, str]] = set()
    for modulo, tecnologia in BIBLIOTECAS_DE_BANCO.items():
        for arquivo, linha in sorted(codigo.importacoes.get(modulo, []), key=lambda o: (str(o[0]), o[1])):
            if not codigo_da_automacao(arquivo, projeto) or modulo in codigo.modulos_locais:
                continue
            relativo = projeto.relativo(arquivo)
            if (tecnologia, relativo) not in vistas:
                vistas.add((tecnologia, relativo))
                achadas.append({"tecnologia": tecnologia, "arquivo": relativo, "linha": linha})
    return sorted(achadas, key=lambda a: (a["arquivo"], a["linha"]))


def _persistencia(projeto: Projeto, codigo: LeituraDoCodigo, manifesto: dict[str, Any], analise: Analise) -> None:
    declarada = manifesto.get("persistencia") if isinstance(manifesto.get("persistencia"), dict) else None
    detectada = persistencia_no_codigo(projeto, codigo)
    analise.persistencia = {"declarada": declarada, "detectada": detectada}
    rotinas = manifesto.get("manutencao") if isinstance(manifesto.get("manutencao"), dict) else {}
    analise.manutencao = [acao for acao, funcao in rotinas.items() if isinstance(funcao, str)]
    tipo = (declarada or {}).get("tipo") or "nenhuma"
    if detectada and tipo == "nenhuma":
        primeira = detectada[0]
        analise.divergencias.append({
            "codigo": "PERSISTENCIA_NAO_DECLARADA", "gravidade": "erro" if contrato_13(projeto) else "aviso",
            "nome": primeira["tecnologia"], "linha": primeira["linha"],
            "mensagem": f"o código abre banco ({primeira['tecnologia']}, {primeira['arquivo']}:{primeira['linha']}) e o "
                        "automation.yaml não declara persistencia: o Portal não sabe que há dados a proteger, copiar "
                        "ou transferir"})


def _mapas_de_segredo(projeto: Projeto) -> list[tuple[str, str, str, str, int]]:
    """``(segredo, campo, variável, arquivo, linha)`` de cada dict literal ``{"chave": {"campo": "VARIAVEL"}}`` num arquivo
    da automação que pede segredos (``.segredo(``/``.segredos(``)."""
    achados: list[tuple[str, str, str, str, int]] = []
    for arquivo in _arquivos_da_automacao(projeto):
        arvore = _arvore(arquivo)
        # Pede segredos: a.segredo(...) ou getattr(a, "segredo") (o SDK pode faltar numa versão antiga).
        if arvore is None or not any((isinstance(no, ast.Attribute) and no.attr in ("segredo", "segredos"))
                                     or (isinstance(no, ast.Constant) and no.value in ("segredo", "segredos"))
                                     for no in ast.walk(arvore)):
            continue
        for no in ast.walk(arvore):
            if not isinstance(no, ast.Dict) or not no.keys:
                continue
            for chave, valor in zip(no.keys, no.values):
                if not (isinstance(chave, ast.Constant) and isinstance(chave.value, str) and isinstance(valor, ast.Dict)
                        and valor.keys):
                    continue
                pares = [(c.value, v.value) for c, v in zip(valor.keys, valor.values)
                         if isinstance(c, ast.Constant) and isinstance(c.value, str)
                         and isinstance(v, ast.Constant) and isinstance(v.value, str) and _NOME_DE_VARIAVEL.match(v.value)]
                if pares and len(pares) == len(valor.keys):
                    for campo, nome in pares:
                        achados.append((chave.value.strip().lower(), campo, nome, projeto.relativo(arquivo), valor.lineno))
    return achados


def alcancaveis(projeto: Projeto) -> set[Path] | None:
    """Os arquivos que a máquina roda: os módulos que a entrada, os testes de prontidão e o cadastro direto alcançam
    pelos imports do próprio projeto (absolutos e relativos). ``None`` se a entrada não é um módulo Python achado."""
    manifesto = projeto.manifesto or {}
    raizes: list[str] = []
    entrada = manifesto.get("entrypoint") if isinstance(manifesto.get("entrypoint"), dict) else {}
    for campo in ("module", "modulo"):
        if isinstance(entrada.get(campo), str):
            raizes.append(entrada[campo])
    testes = manifesto.get("testes") if isinstance(manifesto.get("testes"), dict) else {}
    for teste in testes.get("prontidao") or []:
        if isinstance(teste, dict) and isinstance(teste.get("funcao"), str):
            raizes.append(teste["funcao"].split(":", 1)[0])
    direto = manifesto.get("direto") if isinstance(manifesto.get("direto"), dict) else {}
    for comando in direto.values():
        texto = " ".join(comando) if isinstance(comando, list) else comando if isinstance(comando, str) else ""
        achado = re.search(r"-m\s+([A-Za-z_][A-Za-z0-9_.]*)", texto)
        if achado:
            raizes.append(achado.group(1))
    bases = [base for base in (projeto.pasta / "src", projeto.pasta / "application", projeto.pasta) if base.is_dir()]

    def arquivo_do(modulo: str) -> Path | None:
        partes = modulo.split(".")
        for base in bases:
            candidato = base.joinpath(*partes)
            if candidato.with_suffix(".py").is_file():
                return candidato.with_suffix(".py").resolve()
            if (candidato / "__init__.py").is_file():
                return (candidato / "__init__.py").resolve()
        return None

    def modulo_do(arquivo: Path) -> str | None:
        for base in bases:
            try:
                relativo = arquivo.resolve().relative_to(base.resolve())
            except ValueError:
                continue
            partes = list(relativo.with_suffix("").parts)
            if partes and partes[-1] == "__init__":
                partes = partes[:-1]
            return ".".join(partes) if partes else None
        return None

    pendentes = [arquivo for raiz in raizes if (arquivo := arquivo_do(raiz)) is not None]
    if not pendentes:
        return None
    vistos: set[Path] = set()
    while pendentes:
        arquivo = pendentes.pop()
        if arquivo in vistos:
            continue
        vistos.add(arquivo)
        modulo = modulo_do(arquivo) or ""
        pacote = modulo if arquivo.name == "__init__.py" else modulo.rpartition(".")[0]
        partes = modulo.split(".")  # os pacotes de cima também rodam (o __init__ de cada um)
        for fim in range(1, len(partes)):
            if (pai := arquivo_do(".".join(partes[:fim]))) is not None:
                pendentes.append(pai)
        arvore = _arvore(arquivo)
        for no in ast.walk(arvore) if arvore is not None else []:
            nomes: list[str] = []
            if isinstance(no, ast.Import):
                nomes = [alias.name for alias in no.names]
            elif isinstance(no, ast.ImportFrom):
                if no.level:
                    base = pacote.split(".") if pacote else []
                    base = base[: len(base) - (no.level - 1)] if no.level > 1 else base
                    origem = ".".join([*base, *(no.module.split(".") if no.module else [])])
                else:
                    origem = no.module or ""
                nomes = [origem] + [f"{origem}.{alias.name}" for alias in no.names if origem]
            for nome in nomes:
                if nome and (alvo := arquivo_do(nome)) is not None and alvo not in vistos:
                    pendentes.append(alvo)
    return vistos


def _arquivos_da_automacao(projeto: Projeto) -> list[Path]:
    return [arquivo for arquivo in projeto.arquivos_python if codigo_da_automacao(arquivo, projeto)]


def _arvore(arquivo: Path) -> ast.AST | None:
    try:
        return ast.parse(arquivo.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, ValueError, OSError):
        return None


def _lidas_com_colchete(projeto: Projeto) -> set[tuple[str, int, str]]:
    """As leituras ``os.environ["X"]`` (sem padrão) no nível do módulo: rodam no import e quebram sem a variável. Dentro de
    uma função, só quebram se a função for chamada, o que a leitura do código não sabe (fica para a pessoa decidir)."""
    lidas: set[tuple[str, int, str]] = set()
    for arquivo in _arquivos_da_automacao(projeto):
        arvore = _arvore(arquivo)
        if arvore is None:
            continue
        dentro_de_funcao = {id(sub) for no in ast.walk(arvore) if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                            for sub in ast.walk(no)}
        for no in ast.walk(arvore):
            if id(no) in dentro_de_funcao:
                continue
            if (isinstance(no, ast.Subscript) and isinstance(no.ctx, ast.Load)
                    and ((isinstance(no.value, ast.Attribute) and no.value.attr == "environ")
                         or (isinstance(no.value, ast.Name) and no.value.id == "environ"))
                    and isinstance(no.slice, ast.Constant) and isinstance(no.slice.value, str)):
                lidas.add((projeto.relativo(arquivo), no.lineno, no.slice.value))
    return lidas


# -- segredos e configuração ---------------------------------------------------------------------------------------------

def _segredos(projeto: Projeto, codigo: LeituraDoCodigo, manifesto: dict[str, Any], analise: Analise) -> None:
    por_chave: dict[str, SegredoUsado] = {}
    for indice, declarado in enumerate(manifesto.get("segredos") or []):
        if isinstance(declarado, dict) and declarado.get("chave"):
            chave = str(declarado["chave"])
            segredo = por_chave.setdefault(chave, SegredoUsado(chave))
            segredo.declarado = True
            segredo.campos = [str(c) for c in declarado.get("campos") or []]
            segredo.obrigatorio = bool(declarado.get("obrigatorio", True))
            segredo.origens.append(Origem("automation.yaml", projeto.linha("segredos", indice), "manifesto"))
    for chamada in codigo.chamadas:
        if chamada.nome in ("segredo", "segredos") and chamada.primeiro_texto and codigo_da_automacao(chamada.arquivo, projeto):
            chave = chamada.primeiro_texto.strip().lower().replace(" ", "_")
            segredo = por_chave.setdefault(chave, SegredoUsado(chave))
            segredo.origens.append(Origem(projeto.relativo(chamada.arquivo), chamada.linha, "codigo"))
    for chave, campo, _, arquivo, linha in _mapas_de_segredo(projeto):  # o segredo que o código põe em variáveis
        segredo = por_chave.setdefault(chave, SegredoUsado(chave))
        if campo not in segredo.campos:
            segredo.campos.append(campo)
        if not any(o.tipo == "codigo" for o in segredo.origens):
            segredo.origens.append(Origem(arquivo, linha, "codigo"))
    for arquivo in _arquivos_da_automacao(projeto):  # os campos lidos: a.segredo("dominio", "senha")
        for chave, campo in _campos_lidos(arquivo):
            if chave in por_chave and campo not in por_chave[chave].campos:
                por_chave[chave].campos.append(campo)
    analise.segredos = sorted(por_chave.values(), key=lambda s: s.chave)
    for segredo in analise.segredos:
        if not segredo.declarado:
            analise.divergencias.append({
                "codigo": "SEGREDO_NAO_DECLARADO", "gravidade": "aviso", "nome": segredo.chave,
                "mensagem": f"o código lê o segredo {segredo.chave!r}, que não está em segredos: do automation.yaml "
                            "(o Portal prepara mesmo assim)"})
        elif not any(o.tipo == "codigo" for o in segredo.origens):
            analise.divergencias.append({
                "codigo": "SEGREDO_SEM_USO_DIRETO", "gravidade": "info", "nome": segredo.chave,
                "mensagem": f"o segredo {segredo.chave!r} está declarado e o código não o lê pelo nome escrito"})


def _campos_lidos(arquivo: Path) -> list[tuple[str, str]]:
    try:
        arvore = ast.parse(arquivo.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    pares: list[tuple[str, str]] = []
    for no in ast.walk(arvore):
        if (isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "segredo"
                and len(no.args) >= 2 and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in no.args[:2])):
            pares.append((str(no.args[0].value).strip().lower(), str(no.args[1].value)))
    return pares


def _configuracao(projeto: Projeto, codigo: LeituraDoCodigo, manifesto: dict[str, Any], analise: Analise) -> None:
    declaradas = {str(c.get("chave")): c for c in manifesto.get("configuracao") or [] if isinstance(c, dict) and c.get("chave")}
    usadas = {c.primeiro_texto for c in codigo.chamadas
              if c.nome == "config" and c.primeiro_texto and codigo_da_automacao(c.arquivo, projeto)}
    for chave, campo in declaradas.items():
        analise.configuracao.append({"chave": chave, "rotulo": campo.get("rotulo") or chave, "tipo": campo.get("tipo"),
                                     "obrigatorio": bool(campo.get("obrigatorio")), "padrao": campo.get("padrao"),
                                     "declarada": True, "no_codigo": chave in usadas})
    for chave in sorted(usadas - set(declaradas)):
        analise.configuracao.append({"chave": chave, "rotulo": chave, "tipo": None, "obrigatorio": None, "padrao": None,
                                     "declarada": False, "no_codigo": True})
        analise.divergencias.append({"codigo": "CONFIGURACAO_NAO_DECLARADA", "gravidade": "erro", "nome": chave,
                                     "mensagem": f"o código lê a configuração {chave!r}, que não está em configuracao: "
                                                 "do automation.yaml (ao rodar, dá KeyError)"})


# -- a máquina --------------------------------------------------------------------------------------------------------------

def _maquina(projeto: Projeto, codigo: LeituraDoCodigo, manifesto: dict[str, Any], analise: Analise) -> None:
    requisitos = manifesto.get("requisitos") if isinstance(manifesto.get("requisitos"), dict) else {}
    for programa in requisitos.get("programas") or []:
        if isinstance(programa, str):
            analise.programas.append({"id": programa, "versao": None, "obrigatorio": True, "origem": "automation.yaml"})
        elif isinstance(programa, dict) and programa.get("id"):
            analise.programas.append({"id": programa["id"], "versao": programa.get("versao"),
                                      "obrigatorio": bool(programa.get("obrigatorio", True)), "origem": "automation.yaml"})
    executaveis = sorted({(projeto.relativo(arquivo), linha, texto) for arquivo, linha, texto in codigo.textos
                          if re.match(r"^[A-Za-z]:\\.+\.exe$", texto, re.IGNORECASE) and codigo_da_automacao(arquivo, projeto)})
    for arquivo, linha, texto in executaveis[:10]:
        analise.programas.append({"id": None, "caminho": texto, "versao": None, "obrigatorio": None,
                                  "origem": f"{arquivo}:{linha}"})
    for acesso in requisitos.get("acessos") or []:
        analise.acessos.append({"endereco": acesso, "origem": "automation.yaml"})
    runtime = manifesto.get("runtime") if isinstance(manifesto.get("runtime"), dict) else {}
    arquivo_da_versao = projeto.pasta / ".python-version"
    exata = None
    if arquivo_da_versao.is_file():
        linhas = [l.strip() for l in arquivo_da_versao.read_text(encoding="utf-8", errors="replace").splitlines()
                  if l.strip() and not l.strip().startswith("#")]
        exata = linhas[0] if linhas else None
    analise.python = {"usa": projeto.usa_python, "exata": exata, "do_manifesto": runtime.get("version"),
                      "requires_python": projeto.requires_python, "dependencias": len(projeto.dependencias),
                      "dependencias_em": projeto.onde_dependencias}
    if projeto.usa_python and not exata:
        analise.divergencias.append({"codigo": "PYTHON_SEM_VERSAO_EXATA", "gravidade": "erro", "nome": ".python-version",
                                     "mensagem": "falta o .python-version com a versão exata (ex.: 3.12.10): é por ela que "
                                                 "a máquina escolhe o runtime"})
    execucao = manifesto.get("execution") if isinstance(manifesto.get("execution"), dict) else {}
    modo = execucao.get("mode")
    analise.execucao = {"modo": modo, "sessao_interativa": modo == "tela",
                        "tempo_limite_s": execucao.get("timeout_seconds") or execucao.get("timeout")}


def _gravacao_no_codigo(projeto: Projeto, analise: Analise) -> None:
    """Código que monta caminhos a partir da própria pasta (``__file__``, direto ou por um nome como ``RAIZ = Path(__file__)
    .parents[1]``) e grava arquivos: na máquina, a pasta do código é o pacote assinado (conferido arquivo a arquivo).
    Grave em ``a.pasta_de_dados()``."""
    arvores = {arquivo: arvore for arquivo in _arquivos_da_automacao(projeto) if (arvore := _arvore(arquivo)) is not None}
    derivados: set[str] = set()
    for arvore in arvores.values():
        for no in getattr(arvore, "body", []):
            if isinstance(no, (ast.Assign, ast.AnnAssign)) and no.value is not None and any(
                    isinstance(sub, ast.Name) and sub.id == "__file__" for sub in ast.walk(no.value)):
                alvos = no.targets if isinstance(no, ast.Assign) else [no.target]
                derivados.update(alvo.id for alvo in alvos if isinstance(alvo, ast.Name))
    vistos = 0
    for arquivo, arvore in arvores.items():
        usos = [no.lineno for no in ast.walk(arvore)
                if (isinstance(no, ast.Name) and (no.id == "__file__" or no.id in derivados))
                or (isinstance(no, ast.Attribute) and no.attr in derivados)
                or (isinstance(no, ast.alias) and no.name in derivados)]
        if not usos:
            continue
        grava = [no.lineno for no in ast.walk(arvore) if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute)
                 and no.func.attr in _GRAVACOES]
        if grava and vistos < 10:
            vistos += 1
            analise.divergencias.append({
                "codigo": "GRAVA_NA_PASTA_DO_CODIGO", "gravidade": "aviso", "nome": projeto.relativo(arquivo),
                "linha": min(usos),
                "mensagem": "o código monta caminhos a partir da própria pasta (__file__"
                            + (f" ou {', '.join(sorted(derivados))}" if derivados else "")
                            + ") e grava arquivos: na máquina, a pasta do código é o pacote assinado, conferido arquivo a "
                              "arquivo. Grave em a.pasta_de_dados() (PORTAL_PASTA_DE_DADOS)"})