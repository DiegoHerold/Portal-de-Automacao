"""As dependências Python de uma automação, buscadas pelo Portal ao publicar (10/12/2026).

Quem desenvolve escreve no ``requirements.txt`` só versões exatas (``nome==1.2.3``); o hash é opcional. Ao publicar,
o Portal busca no índice de pacotes (o PyPI, ou um espelho com a mesma API) a wheel de cada linha para a máquina
(Windows 64 bits, o CPython do ``.python-version``) e:

- confere o SHA-256 de cada arquivo contra o que o índice publica (e contra o hash da linha, quando há);
- lê o METADATA de cada wheel e confere que cada dependência dela está na lista, numa versão aceita; a que falta entra
  na versão mais nova aceita, com aviso para fixar no ``requirements.txt``;
- põe as wheels em ``wheels/`` e reescreve o ``requirements.txt`` do pacote com a versão e o hash de cada uma, que é o
  que o Agent aceita (instala sem internet, só do pacote assinado).

O SDK do Portal não está no índice: a wheel dele sai da pasta ``sdk/python`` do Portal, montada aqui de forma
determinística (o mesmo código dá a mesma wheel), e entra mesmo sem linha no ``requirements.txt``. Wheel que veio no repositório (``wheels/``) vale e não é buscada de
novo. Nada aqui executa código de pacote: de uma wheel só se lê o METADATA.

A conferência usa o ``packaging`` (tags, versões, marcadores), que o Portal tem; o PC de quem desenvolve não precisa.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from email.parser import HeaderParser
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Callable, Iterable

from .conformidade.achado import AVISO, ERRO, Achado

INDICE_PADRAO = "https://pypi.org/simple"
NOME_DO_SDK = "portal-automacoes-sdk"
PASTA_DAS_WHEELS = "wheels"
LIMITE_DA_WHEEL = 100 * 1024 * 1024  # o mesmo do Portal por arquivo (zip_validator)
MAXIMO_DE_DEPENDENCIAS = 300
TEMPO_DO_INDICE = 60
DATA_FIXA = (1980, 1, 1, 0, 0, 0)
CABECALHO = ("# Gerado pelo Portal ao publicar: a versão exata e o hash de cada wheel em wheels/.\n"
             "# A máquina instala só daqui, sem internet (pip --no-index --require-hashes).\n")

_LINHA = re.compile(
    r"^(?P<nome>[A-Za-z0-9][A-Za-z0-9._-]*)(?:\[(?P<extras>[A-Za-z0-9,._ -]*)\])?\s*==\s*"
    r"(?P<versao>[A-Za-z0-9][A-Za-z0-9.!+_-]*)(?:\s*;(?P<marcador>[A-Za-z0-9 ._()'<>=!\"\t~-]+?))?"
    r"(?P<hashes>(?:\s+--hash=sha256:[a-fA-F0-9]{64})*)$")


class IndiceIndisponivel(RuntimeError):
    """O índice não respondeu (rede, endereço) ou respondeu fora do formato."""


# -- leitura do requirements.txt --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Linha:
    nome: str  # como escrito
    versao: str
    extras: frozenset[str]
    marcador: str | None
    hashes: frozenset[str]
    numero: int

    @property
    def chave(self) -> str:
        return normalizar(self.nome)


def normalizar(nome: str) -> str:
    """O nome canônico (PEP 503): minúsculo, com hífen."""
    return re.sub(r"[-_.]+", "-", nome).lower()


def ler(texto: str) -> tuple[list[Linha], list[tuple[int, str]]]:
    """As linhas com versão exata (``nome==versão``, hash opcional) e as que não servem. Continuações com ``\\``
    viram uma linha só, como no pip; comentários saem."""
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
    boas: list[Linha] = []
    ruins: list[tuple[int, str]] = []
    for numero, linha in juntas:
        m = _LINHA.match(linha)
        if not m:
            ruins.append((numero, linha))
            continue
        extras = frozenset(normalizar(e) for e in (m["extras"] or "").split(",") if e.strip())
        boas.append(Linha(m["nome"], m["versao"], extras, (m["marcador"] or "").strip() or None,
                          frozenset(h.lower() for h in re.findall(r"--hash=sha256:([a-fA-F0-9]{64})", m["hashes"])),
                          numero))
    return boas, ruins


# -- a máquina de destino ---------------------------------------------------------------------------------------------
def ambiente(versao_python: str) -> dict[str, str]:
    """Os marcadores (PEP 508) da máquina que instala: Windows 64 bits, CPython da versão exata."""
    curta = ".".join(versao_python.split(".")[:2])
    return {"implementation_name": "cpython", "implementation_version": versao_python, "os_name": "nt",
            "platform_machine": "AMD64", "platform_release": "", "platform_system": "Windows",
            "platform_version": "", "python_full_version": versao_python, "platform_python_implementation": "CPython",
            "python_version": curta, "sys_platform": "win32"}


def tags(versao_python: str) -> dict[Any, int]:
    """As tags de wheel que a máquina instala, da preferida para a menos preferida."""
    from packaging import tags as _tags

    maior, menor = (int(p) for p in versao_python.split(".")[:2])
    interpretador = f"cp{maior}{menor}"
    lista = [*_tags.cpython_tags((maior, menor), abis=[interpretador], platforms=["win_amd64"]),
             *_tags.compatible_tags((maior, menor), interpretador, ["win_amd64"])]
    return {tag: ordem for ordem, tag in enumerate(lista)}


# -- índice ---------------------------------------------------------------------------------------------------------
class Indice:
    """Um índice com a API simples em JSON (PEP 691), como o PyPI e os espelhos. Só HTTPS (HTTP só se o próprio
    endereço configurado for HTTP, num espelho interno)."""

    def __init__(self, url: str = INDICE_PADRAO, *, tempo: float = TEMPO_DO_INDICE,
                 abrir: Callable[..., Any] | None = None) -> None:
        self.url = url.rstrip("/") + "/"
        self._esquemas = {"https"} | ({"http"} if self.url.startswith("http://") else set())
        if urllib.parse.urlsplit(self.url).scheme not in self._esquemas:
            raise ValueError("o índice precisa de um endereço https://")
        self._tempo = tempo
        self._abrir = abrir or urllib.request.urlopen
        self._projetos: dict[str, list[dict[str, Any]]] = {}

    def arquivos(self, nome: str) -> list[dict[str, Any]]:
        """Os arquivos do projeto: ``nome_do_arquivo``, ``url``, ``sha256``, ``retirado``."""
        chave = normalizar(nome)
        if chave in self._projetos:
            return self._projetos[chave]
        endereco = urllib.parse.urljoin(self.url, f"{chave}/")
        pedido = urllib.request.Request(endereco, headers={"Accept": "application/vnd.pypi.simple.v1+json"})
        try:
            with self._abrir(pedido, timeout=self._tempo) as resposta:
                dados = json.loads(resposta.read(64 * 1024 * 1024))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self._projetos[chave] = []
                return []
            raise IndiceIndisponivel(f"o índice respondeu {exc.code} para {chave}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise IndiceIndisponivel(f"não deu para ler {chave} no índice: {getattr(exc, 'reason', exc)}") from exc
        lista = []
        for arquivo in dados.get("files") or []:
            sha = str((arquivo.get("hashes") or {}).get("sha256") or "").lower()
            url = urllib.parse.urljoin(endereco, str(arquivo.get("url") or ""))
            if not re.fullmatch(r"[0-9a-f]{64}", sha) or urllib.parse.urlsplit(url).scheme not in self._esquemas:
                continue  # sem hash publicado ou fora de HTTPS: não serve
            lista.append({"nome_do_arquivo": str(arquivo.get("filename") or ""), "url": url, "sha256": sha,
                          "retirado": bool(arquivo.get("yanked"))})
        self._projetos[chave] = lista
        return lista

    def baixar(self, url: str, destino: Path, limite: int = LIMITE_DA_WHEEL) -> None:
        if urllib.parse.urlsplit(url).scheme not in self._esquemas:
            raise IndiceIndisponivel("endereço de arquivo fora de HTTPS")
        try:
            with self._abrir(urllib.request.Request(url), timeout=self._tempo) as resposta, destino.open("wb") as saida:
                total = 0
                while bloco := resposta.read(1024 * 1024):
                    total += len(bloco)
                    if total > limite:
                        raise IndiceIndisponivel(f"o arquivo passa de {limite // (1024 * 1024)} MB")
                    saida.write(bloco)
        except (urllib.error.URLError, OSError) as exc:
            raise IndiceIndisponivel(f"não deu para baixar {PurePosixPath(urllib.parse.urlsplit(url).path).name}: "
                                     f"{getattr(exc, 'reason', exc)}") from exc


# -- resultado --------------------------------------------------------------------------------------------------------
@dataclass
class Wheel:
    nome: str  # canônico
    versao: str
    nome_do_arquivo: str
    arquivo: Path  # onde está no Portal
    sha256: str
    tamanho: int
    fonte: str  # indice, sdk ou repositorio
    pedida: bool  # está no requirements.txt (senão: acrescentada por ser dependência de outra)

    @property
    def caminho_no_pacote(self) -> str:
        return f"{PASTA_DAS_WHEELS}/{self.nome_do_arquivo}"

    def como_dict(self) -> dict[str, Any]:
        return {"nome": self.nome, "versao": self.versao, "arquivo": self.nome_do_arquivo, "sha256": self.sha256,
                "tamanho": self.tamanho, "fonte": self.fonte, "pedida": self.pedida}


@dataclass
class Preparadas:
    wheels: list[Wheel] = field(default_factory=list)
    requirements: str = ""
    achados: list[Achado] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(a.gravidade == ERRO for a in self.achados)

    def como_dict(self) -> list[dict[str, Any]]:
        return [w.como_dict() for w in sorted(self.wheels, key=lambda w: w.nome)]


@dataclass
class _Escolha:
    nome: str
    versao: str
    extras: set[str]
    pedida: bool
    hashes: frozenset[str] = frozenset()
    wheel: Wheel | None = None
    requisitos: list[Any] | None = None  # Requirement do METADATA
    vista_com: frozenset[str] | None = None  # os extras com que os requisitos já foram conferidos


# -- preparo ------------------------------------------------------------------------------------------------------
def preparar(requirements: str, versao_python: str, cache: Path | str, *, indice: Indice | None = None,
             pasta_do_sdk: Path | str | None = None, no_repositorio: dict[str, Path] | None = None,
             extras_do_sdk: Iterable[str] = ()) -> Preparadas:
    """Busca e confere as wheels do ``requirements.txt`` para a máquina. ``no_repositorio``: as wheels que já vieram
    no projeto (caminho no pacote -> arquivo). ``cache``: pasta do Portal onde as wheels baixadas ficam, por hash.

    O SDK entra mesmo sem linha no ``requirements.txt``, na versão deste Portal (18/12/2026): sem ele a máquina não
    roda nem as rotinas de dados ("No module named portal_automacoes"). ``extras_do_sdk``: os do ``pyproject.toml``."""
    from packaging.requirements import InvalidRequirement, Requirement
    from packaging.specifiers import SpecifierSet
    from packaging.utils import InvalidWheelFilename, parse_wheel_filename
    from packaging.version import InvalidVersion, Version

    resultado = Preparadas()
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    indice = indice or Indice()
    alvo = ambiente(versao_python)
    preferidas = tags(versao_python)
    linhas, ruins = ler(requirements)
    for numero, linha in ruins[:10]:
        resultado.achados.append(Achado(
            "DEPENDENCIA_SEM_VERSAO_EXATA", ERRO, f"a linha {linha[:80]!r} não fixa uma versão exata (nome==versão)",
            "requirements.txt", numero, sugestao="escreva só nome==versão (ex.: pyyaml==6.0.3); o Portal busca a wheel "
            "e o hash ao publicar"))
    if ruins:
        return resultado

    def versao_de(texto: str) -> Version | None:
        try:
            return Version(texto)
        except InvalidVersion:
            return None

    # As wheels que vieram no repositório, por (nome, versão).
    do_repositorio: dict[tuple[str, str], tuple[str, Path]] = {}
    for caminho, arquivo in (no_repositorio or {}).items():
        nome_do_arquivo = PurePosixPath(caminho).name
        try:
            nome, versao, _, _ = parse_wheel_filename(nome_do_arquivo)
        except InvalidWheelFilename:
            continue
        do_repositorio[(str(nome), str(versao))] = (nome_do_arquivo, arquivo)

    escolhas: dict[str, _Escolha] = {}
    for linha in linhas:
        if linha.marcador and not _vale(linha.marcador, alvo, Requirement):
            continue  # não é para Windows/esta versão do Python: não vai para a máquina
        if versao_de(linha.versao) is None:
            resultado.achados.append(Achado("DEPENDENCIA_SEM_VERSAO_EXATA", ERRO, f"{linha.nome}=={linha.versao}: a "
                                            "versão não é válida", "requirements.txt", linha.numero))
            continue
        anterior = escolhas.get(linha.chave)
        if anterior is not None:
            if versao_de(anterior.versao) != versao_de(linha.versao):
                resultado.achados.append(Achado("DEPENDENCIA_REPETIDA", ERRO, f"{linha.nome} aparece com duas versões "
                                                f"({anterior.versao} e {linha.versao})", "requirements.txt", linha.numero,
                                                sugestao="deixe uma linha só"))
            anterior.extras |= set(linha.extras)
            continue
        escolhas[linha.chave] = _Escolha(linha.chave, linha.versao, set(linha.extras), True, linha.hashes)
    if not resultado.ok:
        return resultado

    if pasta_do_sdk is not None and NOME_DO_SDK not in escolhas:
        escolhas[NOME_DO_SDK] = _Escolha(NOME_DO_SDK, versao_do_sdk_em(pasta_do_sdk),
                                         {normalizar(e) for e in extras_do_sdk}, False)

    fila = list(escolhas)
    while fila:
        chave = fila.pop(0)
        escolha = escolhas[chave]
        if escolha.wheel is None:
            achado = _obter(escolha, indice, cache, preferidas, versao_python, do_repositorio, pasta_do_sdk,
                            parse_wheel_filename, versao_de)
            if achado is not None:
                resultado.achados.append(achado)
                continue
            assert escolha.wheel is not None
            metadados = _metadados(escolha.wheel.arquivo)
            if metadados is None:
                resultado.achados.append(Achado("WHEEL_INVALIDA", ERRO, f"{escolha.wheel.nome_do_arquivo} não tem um "
                                                "METADATA legível", "requirements.txt",
                                                sugestao="escolha outra versão desta dependência"))
                continue
            pede_python = metadados.get("Requires-Python")
            if pede_python:
                try:
                    if not SpecifierSet(pede_python).contains(versao_python, prereleases=True):
                        resultado.achados.append(Achado(
                            "DEPENDENCIA_PARA_OUTRO_PYTHON", ERRO, f"{escolha.nome}=={escolha.versao} pede Python "
                            f"{pede_python}, e a máquina usa {versao_python}", "requirements.txt",
                            sugestao="escolha uma versão desta dependência que aceite este Python"))
                except Exception:  # noqa: BLE001 - especificação torta no METADATA: não decide por ela
                    pass
            escolha.requisitos = []
            for texto in metadados.get_all("Requires-Dist") or []:
                try:
                    escolha.requisitos.append(Requirement(texto))
                except InvalidRequirement:
                    continue
        if escolha.requisitos is None:
            continue
        extras = frozenset(escolha.extras)
        if extras == escolha.vista_com:
            continue
        escolha.vista_com = extras
        for requisito in escolha.requisitos:
            if requisito.marker is not None and not any(
                    requisito.marker.evaluate({**alvo, "extra": extra}) for extra in ("", *sorted(extras))):
                continue
            dependencia = normalizar(requisito.name)
            pedidos = {normalizar(e) for e in requisito.extras}
            existente = escolhas.get(dependencia)
            if existente is not None:
                versao = versao_de(existente.versao)
                if versao is not None and not requisito.specifier.contains(versao, prereleases=True):
                    resultado.achados.append(Achado(
                        "DEPENDENCIA_EM_CONFLITO", ERRO, f"{escolha.nome}=={escolha.versao} pede {dependencia}"
                        f"{requisito.specifier}, e a lista tem {dependencia}=={existente.versao}", "requirements.txt",
                        sugestao=f"troque a versão de {dependencia} (ou a de {escolha.nome}) no requirements.txt"))
                if not pedidos <= existente.extras:
                    existente.extras |= pedidos
                    fila.append(dependencia)
                continue
            if len(escolhas) >= MAXIMO_DE_DEPENDENCIAS:
                resultado.achados.append(Achado("DEPENDENCIAS_DEMAIS", ERRO, f"mais de {MAXIMO_DE_DEPENDENCIAS} "
                                                "dependências", "requirements.txt"))
                return resultado
            versao = _melhor_versao(dependencia, requisito.specifier, indice, preferidas, parse_wheel_filename)
            if versao is None:
                resultado.achados.append(Achado(
                    "DEPENDENCIA_SEM_WHEEL", ERRO, f"{escolha.nome}=={escolha.versao} pede {dependencia}"
                    f"{requisito.specifier or ''}, e o índice não tem wheel dela para Windows 64 bits com Python "
                    f"{versao_python}", "requirements.txt",
                    sugestao=f"fixe no requirements.txt uma versão de {dependencia} que tenha wheel para win_amd64"))
                continue
            escolhas[dependencia] = _Escolha(dependencia, versao, set(pedidos), False)
            fila.append(dependencia)

    acrescentadas = sorted(f"{e.nome}=={e.versao}" for e in escolhas.values()
                           if not e.pedida and e.wheel and e.nome != NOME_DO_SDK)
    if acrescentadas:
        mais = f" e mais {len(acrescentadas) - 6}" if len(acrescentadas) > 6 else ""
        resultado.achados.append(Achado(
            "DEPENDENCIA_ACRESCENTADA", AVISO, f"o requirements.txt não fixa {', '.join(acrescentadas[:6])}{mais}, que "
            "as outras pedem: entraram na versão mais nova aceita", "requirements.txt",
            sugestao="fixe estas linhas no requirements.txt para publicar sempre as mesmas versões"))
    resultado.wheels = [e.wheel for e in escolhas.values() if e.wheel is not None]
    if resultado.ok:
        linhas_novas = [f"{w.nome}=={w.versao} --hash=sha256:{w.sha256}" for w in sorted(resultado.wheels,
                                                                                         key=lambda w: w.nome)]
        resultado.requirements = CABECALHO + "\n".join(linhas_novas) + "\n"
    return resultado


def _vale(marcador: str, alvo: dict[str, str], requirement: Any) -> bool:
    try:
        return bool(requirement(f"x; {marcador}").marker.evaluate({**alvo, "extra": ""}))
    except Exception:  # noqa: BLE001 - marcador que não se lê: fica (a máquina decide)
        return True


def _obter(escolha: _Escolha, indice: Indice, cache: Path, preferidas: dict[Any, int], versao_python: str,
           do_repositorio: dict[tuple[str, str], tuple[str, Path]], pasta_do_sdk: Path | str | None,
           parse_wheel_filename: Any, versao_de: Callable[[str], Any]) -> Achado | None:
    """Põe em ``escolha.wheel`` o arquivo da versão escolhida: do repositório, do SDK do Portal ou do índice."""
    versao_pedida = versao_de(escolha.versao)
    for (nome, versao), (nome_do_arquivo, arquivo) in do_repositorio.items():
        if normalizar(nome) == escolha.nome and versao_de(versao) == versao_pedida:
            tag = _melhor_tag(nome_do_arquivo, preferidas, parse_wheel_filename)
            if tag is None:
                return Achado("WHEEL_PARA_OUTRA_MAQUINA", ERRO, f"{nome_do_arquivo} não instala em Windows 64 bits com "
                              f"Python {versao_python}", f"{PASTA_DAS_WHEELS}/{nome_do_arquivo}",
                              sugestao="tire a wheel do repositório: o Portal busca a certa ao publicar")
            sha, tamanho = _sha256(arquivo), arquivo.stat().st_size
            if escolha.hashes and sha not in escolha.hashes:
                return Achado("WHEEL_COM_HASH_DIFERENTE", ERRO, f"o hash de {nome_do_arquivo} não é o que o "
                              "requirements.txt trava", f"{PASTA_DAS_WHEELS}/{nome_do_arquivo}",
                              sugestao="tire o hash da linha (o Portal calcula) ou baixe a wheel de novo")
            escolha.wheel = Wheel(escolha.nome, escolha.versao, nome_do_arquivo, arquivo, sha, tamanho, "repositorio",
                                  escolha.pedida)
            return None
    if escolha.nome == NOME_DO_SDK:
        if pasta_do_sdk is None:
            return Achado("SDK_INDISPONIVEL", ERRO, f"o {NOME_DO_SDK} não está no índice e este Portal não tem o SDK "
                          "para montar a wheel", "requirements.txt")
        versao_do_sdk = versao_do_sdk_em(pasta_do_sdk)
        if versao_de(versao_do_sdk) != versao_pedida:
            return Achado("SDK_EM_OUTRA_VERSAO", ERRO, f"o requirements.txt pede {NOME_DO_SDK}=={escolha.versao}, e o "
                          f"Portal tem o SDK {versao_do_sdk}", "requirements.txt",
                          sugestao=f"tire a linha do {NOME_DO_SDK}: o Portal põe o SDK dele no pacote")
        arquivo = montar_wheel_do_sdk(pasta_do_sdk, cache / "sdk")
        sha = _sha256(arquivo)
        if escolha.hashes and sha not in escolha.hashes:
            return Achado("WHEEL_COM_HASH_DIFERENTE", ERRO, f"o hash do {NOME_DO_SDK} {versao_do_sdk} montado pelo "
                          "Portal não é o da linha", "requirements.txt",
                          sugestao="tire o hash da linha do SDK: o Portal monta a wheel e calcula")
        escolha.wheel = Wheel(escolha.nome, versao_do_sdk, arquivo.name, arquivo, sha, arquivo.stat().st_size, "sdk",
                              escolha.pedida)
        return None
    try:
        arquivos = indice.arquivos(escolha.nome)
    except IndiceIndisponivel as exc:
        return Achado("INDICE_INDISPONIVEL", ERRO, f"{exc}", "requirements.txt",
                      sugestao="confira se o servidor do Portal alcança o índice de pacotes (PyPI) e prepare de novo")
    da_versao = []
    for item in arquivos:
        if not item["nome_do_arquivo"].endswith(".whl"):
            continue
        try:
            nome, versao, _, _ = parse_wheel_filename(item["nome_do_arquivo"])
        except Exception:  # noqa: BLE001 - nome fora do padrão: ignora
            continue
        if normalizar(str(nome)) == escolha.nome and versao == versao_pedida:
            da_versao.append(item)
    if not da_versao:
        existe = any(not i["nome_do_arquivo"].endswith(".whl") for i in arquivos) or arquivos
        return Achado("DEPENDENCIA_SEM_WHEEL", ERRO, f"{escolha.nome}=={escolha.versao} "
                      + ("não tem wheel no índice (só o código-fonte)" if existe else "não existe no índice"),
                      "requirements.txt", sugestao="escolha uma versão que tenha wheel para Windows 64 bits")
    candidatas = [(t, i) for i in da_versao if not i["retirado"]
                  for t in [_melhor_tag(i["nome_do_arquivo"], preferidas, parse_wheel_filename)] if t is not None]
    if not candidatas:
        retirada = all(i["retirado"] for i in da_versao)
        return Achado("DEPENDENCIA_SEM_WHEEL", ERRO, f"{escolha.nome}=={escolha.versao} "
                      + ("foi retirada do índice (yanked)" if retirada else
                         f"não tem wheel para Windows 64 bits com Python {versao_python}"),
                      "requirements.txt", sugestao="escolha outra versão desta dependência")
    _, item = min(candidatas, key=lambda par: (par[0], par[1]["nome_do_arquivo"]))
    if escolha.hashes and item["sha256"] not in escolha.hashes:
        return Achado("WHEEL_COM_HASH_DIFERENTE", ERRO, f"o índice publica {item['nome_do_arquivo']} com um hash que o "
                      "requirements.txt não trava", "requirements.txt",
                      sugestao="tire o hash da linha (o Portal calcula) ou gere de novo com --generate-hashes")
    try:
        arquivo = _do_cache_ou_baixar(item, indice, cache)
    except IndiceIndisponivel as exc:
        return Achado("INDICE_INDISPONIVEL", ERRO, str(exc), "requirements.txt",
                      sugestao="confira se o servidor do Portal alcança o índice de pacotes (PyPI) e prepare de novo")
    escolha.wheel = Wheel(escolha.nome, escolha.versao, item["nome_do_arquivo"], arquivo, item["sha256"],
                          arquivo.stat().st_size, "indice", escolha.pedida)
    return None


def _melhor_tag(nome_do_arquivo: str, preferidas: dict[Any, int], parse_wheel_filename: Any) -> int | None:
    try:
        _, _, _, marcas = parse_wheel_filename(nome_do_arquivo)
    except Exception:  # noqa: BLE001
        return None
    ordens = [preferidas[m] for m in marcas if m in preferidas]
    return min(ordens) if ordens else None


def _melhor_versao(nome: str, especificacao: Any, indice: Indice, preferidas: dict[Any, int],
                   parse_wheel_filename: Any) -> str | None:
    """A versão mais nova aceita que tem wheel para a máquina (sem pré-lançamento, salvo se só ele servir)."""
    try:
        arquivos = indice.arquivos(nome)
    except IndiceIndisponivel:
        return None
    versoes = set()
    for item in arquivos:
        if item["retirado"] or not item["nome_do_arquivo"].endswith(".whl"):
            continue
        if _melhor_tag(item["nome_do_arquivo"], preferidas, parse_wheel_filename) is None:
            continue
        try:
            _, versao, _, _ = parse_wheel_filename(item["nome_do_arquivo"])
        except Exception:  # noqa: BLE001
            continue
        versoes.add(versao)
    aceitas = list(especificacao.filter(sorted(versoes)))
    return str(max(aceitas)) if aceitas else None


def _do_cache_ou_baixar(item: dict[str, Any], indice: Indice, cache: Path) -> Path:
    pasta = cache / item["sha256"][:2] / item["sha256"]
    arquivo = pasta / item["nome_do_arquivo"]
    if arquivo.is_file() and _sha256(arquivo) == item["sha256"]:
        return arquivo
    pasta.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=pasta, suffix=".parcial", delete=False) as temporario:
        parcial = Path(temporario.name)
    try:
        indice.baixar(item["url"], parcial)
        if _sha256(parcial) != item["sha256"]:
            raise IndiceIndisponivel(f"{item['nome_do_arquivo']} chegou com um hash diferente do publicado no índice")
        if not zipfile.is_zipfile(parcial):
            raise IndiceIndisponivel(f"{item['nome_do_arquivo']} não é uma wheel válida")
        parcial.replace(arquivo)
    finally:
        parcial.unlink(missing_ok=True)
    return arquivo


def _metadados(arquivo: Path) -> Any:
    """O METADATA da wheel (só lido, nunca executado)."""
    try:
        with zipfile.ZipFile(arquivo) as zf:
            nomes = [n for n in zf.namelist() if n.count("/") == 1 and n.endswith(".dist-info/METADATA")]
            if len(nomes) != 1 or zf.getinfo(nomes[0]).file_size > 4 * 1024 * 1024:
                return None
            texto = zf.read(nomes[0]).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, OSError, KeyError):
        return None
    return HeaderParser().parsestr(texto)


def _sha256(caminho: Path) -> str:
    resumo = hashlib.sha256()
    with caminho.open("rb") as f:
        while bloco := f.read(1024 * 1024):
            resumo.update(bloco)
    return resumo.hexdigest()


# -- a wheel do SDK -------------------------------------------------------------------------------------------------
def versao_do_sdk_em(pasta_do_sdk: Path | str) -> str:
    texto = (Path(pasta_do_sdk) / "portal_automacoes" / "_versao.py").read_text(encoding="utf-8")
    m = re.search(r'^VERSAO\s*=\s*"([^"]+)"', texto, re.MULTILINE)
    if not m:
        raise ValueError("o SDK não diz a versão")
    return m.group(1)


def extras_do_sdk_em(pyproject: str) -> set[str]:
    """Os extras do SDK que o ``[project] dependencies`` do ``pyproject.toml`` pede (``portal-automacoes-sdk[imagens]``)."""
    import tomllib  # Python 3.11+ (o do Portal)

    try:
        projeto = tomllib.loads(pyproject).get("project")
    except tomllib.TOMLDecodeError:
        return set()
    pedidas = projeto.get("dependencies") if isinstance(projeto, dict) else None
    extras: set[str] = set()
    for texto in pedidas if isinstance(pedidas, list) else []:
        lida = re.match(r"\s*([A-Za-z0-9._-]+)\s*\[([^\]]*)\]", str(texto))
        if lida and normalizar(lida.group(1)) == NOME_DO_SDK:
            extras |= {normalizar(e.strip()) for e in lida.group(2).split(",") if e.strip()}
    return extras


def montar_wheel_do_sdk(pasta_do_sdk: Path | str, destino: Path | str) -> Path:
    """A wheel pura do SDK, determinística: arquivos em ordem, data fixa. Leva o código, os contratos e os modelos
    (o mesmo que o ``pyproject.toml`` empacota) e os metadados dele."""
    import tomllib

    raiz = Path(pasta_do_sdk)
    projeto = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    versao = versao_do_sdk_em(raiz)
    distribuicao = f"{re.sub(r'[-_.]+', '_', projeto['name'])}-{versao}"
    padroes = (tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))
               .get("tool", {}).get("setuptools", {}).get("package-data", {}).get("portal_automacoes", []))
    conteudo: dict[str, bytes] = {}
    pacote = raiz / "portal_automacoes"
    for arquivo in sorted(pacote.rglob("*")):
        if not arquivo.is_file() or "__pycache__" in arquivo.parts:
            continue
        relativo = arquivo.relative_to(pacote).as_posix()
        if arquivo.suffix == ".py" or any(PurePosixPath(relativo).match(p) for p in padroes):
            conteudo[f"portal_automacoes/{relativo}"] = arquivo.read_bytes()
    metadados = ["Metadata-Version: 2.1", f"Name: {projeto['name']}", f"Version: {versao}"]
    if projeto.get("description"):
        metadados.append(f"Summary: {projeto['description']}")
    if projeto.get("requires-python"):
        metadados.append(f"Requires-Python: {projeto['requires-python']}")
    metadados += [f"Requires-Dist: {r}" for r in projeto.get("dependencies", [])]
    for extra, lista in sorted(projeto.get("optional-dependencies", {}).items()):
        metadados.append(f"Provides-Extra: {extra}")
        for requisito in lista:
            base, _, marcador = requisito.partition(";")
            condicao = f'({marcador.strip()}) and extra == "{extra}"' if marcador.strip() else f'extra == "{extra}"'
            metadados.append(f"Requires-Dist: {base.strip()}; {condicao}")
    info = f"{distribuicao}.dist-info"
    conteudo[f"{info}/METADATA"] = ("\n".join(metadados) + "\n").encode("utf-8")
    conteudo[f"{info}/WHEEL"] = (b"Wheel-Version: 1.0\nGenerator: portal-automacoes (dependencias)\n"
                                 b"Root-Is-Purelib: true\nTag: py3-none-any\n")
    scripts = projeto.get("scripts") or {}
    if scripts:
        conteudo[f"{info}/entry_points.txt"] = ("[console_scripts]\n" + "".join(
            f"{nome} = {alvo}\n" for nome, alvo in sorted(scripts.items()))).encode("utf-8")
    registro = io.StringIO()
    for caminho, dados in sorted(conteudo.items()):
        resumo = base64.urlsafe_b64encode(hashlib.sha256(dados).digest()).rstrip(b"=").decode("ascii")
        registro.write(f"{caminho},sha256={resumo},{len(dados)}\n")
    registro.write(f"{info}/RECORD,,\n")
    conteudo[f"{info}/RECORD"] = registro.getvalue().encode("utf-8")
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    final = destino / f"{distribuicao}-py3-none-any.whl"
    with tempfile.NamedTemporaryFile(dir=destino, suffix=".parcial", delete=False) as temporario:
        parcial = Path(temporario.name)
    try:
        with zipfile.ZipFile(parcial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            # O RECORD por último, como o pip espera; o resto em ordem.
            for caminho in [*sorted(c for c in conteudo if not c.endswith("/RECORD")), f"{info}/RECORD"]:
                entrada = zipfile.ZipInfo(caminho, date_time=DATA_FIXA)
                entrada.compress_type = zipfile.ZIP_DEFLATED
                entrada.external_attr = 0o644 << 16
                entrada.create_system = 0
                zf.writestr(entrada, conteudo[caminho])
        parcial.replace(final)
    finally:
        parcial.unlink(missing_ok=True)
    return final


# -- no pacote --------------------------------------------------------------------------------------------------------
def no_pacote(plano: Any, raiz: Path | str, preparadas: Preparadas) -> Callable[[str], BinaryIO]:
    """Põe no plano as wheels e o ``requirements.txt`` reescrito, e devolve como abrir cada arquivo para o
    ``pacote.montar``: as wheels vêm do cache do Portal, o ``requirements.txt`` do texto novo, o resto da pasta."""
    from .pacote import Arquivo

    raiz = Path(raiz)
    texto = preparadas.requirements.encode("utf-8")
    wheels = {w.caminho_no_pacote: w for w in preparadas.wheels}
    plano.incluidos = [a for a in plano.incluidos
                       if a.caminho != "requirements.txt" and not (a.caminho.startswith(PASTA_DAS_WHEELS + "/")
                                                                   and a.caminho.endswith(".whl"))]
    plano.incluidos.append(Arquivo("requirements.txt", len(texto)))
    plano.incluidos += [Arquivo(c, w.tamanho) for c, w in sorted(wheels.items())]

    def abrir(caminho: str) -> BinaryIO:
        if caminho == "requirements.txt":
            return io.BytesIO(texto)
        if caminho in wheels:
            return wheels[caminho].arquivo.open("rb")
        return (raiz / caminho).open("rb")

    return abrir


def wheels_no_repositorio(plano: Any, raiz: Path | str) -> dict[str, Path]:
    """As wheels que o projeto trouxe em ``wheels/`` (só as que entram no pacote)."""
    raiz = Path(raiz)
    return {a.caminho: raiz / a.caminho for a in plano.incluidos
            if a.caminho.startswith(PASTA_DAS_WHEELS + "/") and a.caminho.endswith(".whl") and a.caminho.count("/") == 1}


__all__ = ["Indice", "IndiceIndisponivel", "Linha", "Preparadas", "Wheel", "ambiente", "extras_do_sdk_em", "ler",
           "montar_wheel_do_sdk", "no_pacote", "normalizar", "preparar", "tags", "versao_do_sdk_em",
           "wheels_no_repositorio"]

