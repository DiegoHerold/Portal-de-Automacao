"""``portal-automacoes prontidao``: os testes de prontidão, na máquina onde a automação vai rodar (0.11.0).

    portal-automacoes prontidao [pasta] [--json] [--so CHAVE ...] [--configuracao ARQ] [--evidencias PASTA]

Prontidão responde a uma pergunta só: **esta máquina consegue rodar esta versão?** O Agent roda estes testes ao
instalar uma versão (com o Python e o ambiente dela) e só deixa a versão disponível se todos os obrigatórios passarem.
Nenhum teste de prontidão faz operação real (gravar, transmitir, lançar, enviar): ele confere que o programa está lá,
a pasta existe, o endereço responde, a configuração tem valor.

Dois grupos, nesta ordem:

- **os do padrão**, que valem para toda automação Python e não precisam ser escritos: ``padrao.python`` (o Python é o
  do ``.python-version``), ``padrao.dependencias`` (cada dependência declarada está instalada, na versão pedida),
  ``padrao.sdk`` (o SDK atende ``sdk.minimo``), ``padrao.entrada`` (o módulo do entrypoint é encontrado),
  ``padrao.configuracao`` (os campos obrigatórios têm valor) e ``padrao.acessos`` (cada endereço de
  ``requisitos.acessos`` responde). Só entra o que se aplica ao projeto;
- **os da automação**, declarados em ``testes.prontidao``: cada um é uma função ``modulo:funcao`` que recebe o
  verificador ``t`` e confere com ``t.conferir(condicao, esperado, obtido)``.

Regras que não dependem de quem escreveu o teste:

- cada teste roda num processo próprio, com o tempo limite dele (``tempo_limite_s``, padrão 120 s);
- teste que termina sem conferir nada é **reprovado**: passar sem olhar não é passar;
- ``t.nao_verificavel(motivo)`` diz que não dá para conferir sozinho. Num teste obrigatório isso deixa a máquina
  **não pronta**, esperando alguém conferir; nunca conta como aprovado.

Sai com 0 se todos os obrigatórios passaram, 1 se não, 2 se não deu para ler o projeto. ``--json`` imprime o resultado
inteiro (o mesmo que o Agent manda ao Portal).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlsplit

from ._versao import VERSAO as VERSAO_SDK
from .configuracao import PASTA_DA_AUTOMACAO, Configuracao, ConfiguracaoAusente
from .manifesto import ManifestoInvalido, ler_manifesto

TEMPO_PADRAO_S = 120
APROVADO, REPROVADO, NAO_VERIFICAVEL = "aprovado", "reprovado", "nao_verificavel"
BASES_DO_CODIGO = ("", "application", "src")
LIMITE_DA_SAIDA = 4000
TIPOS_PYTHON = {"python-module", "python-function"}
_REQUISITO = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")


class TesteReprovado(AssertionError):
    """Uma conferência falhou: o esperado não aconteceu."""


class NaoVerificavel(Exception):
    """Não dá para conferir sozinho nesta máquina (precisa de uma pessoa ou de algo que o teste não alcança)."""


@dataclass
class Resultado:
    chave: str
    nome: str
    origem: str  # padrao | automacao
    obrigatorio: bool
    situacao: str
    duracao_ms: int = 0
    descricao: str | None = None
    esperado: str | None = None
    obtido: str | None = None
    erro: str | None = None
    conferencias: list[dict[str, Any]] = field(default_factory=list)
    mensagens: list[str] = field(default_factory=list)
    evidencias: list[dict[str, Any]] = field(default_factory=list)
    saida: str | None = None


# -- o verificador que cada teste recebe ---------------------------------------------------------------------------

class Verificador:
    """O ``t`` dos testes de prontidão. Conferir é a única forma de um teste passar."""

    def __init__(self, pasta: Path, manifesto: dict[str, Any], configuracao: Configuracao, evidencias: Path) -> None:
        self.pasta = pasta
        self.manifesto = manifesto
        self._configuracao = configuracao
        self._pasta_evidencias = evidencias
        self.conferencias: list[dict[str, Any]] = []
        self.mensagens: list[str] = []
        self.evidencias: list[dict[str, Any]] = []

    def config(self, chave: str, padrao: Any = ...) -> Any:
        """A configuração desta máquina (a mesma que ``a.config`` lê na automação)."""
        return self._configuracao.valor(chave) if padrao is ... else self._configuracao.valor(chave, padrao)

    def conferir(self, condicao: Any, esperado: str, obtido: Any = None, *, seguir: bool = False) -> bool:
        """Registra uma conferência. Falhou: reprova o teste na hora (``seguir=True`` anota e continua, para conferir
        várias coisas e mostrar todas; o teste sai reprovado do mesmo jeito)."""
        ok = bool(condicao)
        self.conferencias.append({"esperado": _curto(esperado), "obtido": _texto(obtido), "ok": ok})
        if not ok and not seguir:
            raise TesteReprovado(esperado)
        return ok

    def nao_verificavel(self, motivo: str) -> NoReturn:
        raise NaoVerificavel(motivo)

    def log(self, texto: str) -> None:
        self.mensagens.append(_curto(str(texto)))

    def alcanca(self, endereco: str, tempo_s: float = 5.0) -> bool:
        """Abre uma conexão TCP com ``https://host[:porta]``, ``http://...`` ou ``host:porta``. Não envia nada."""
        host, porta = endereco_e_porta(endereco)
        try:
            with socket.create_connection((host, porta), timeout=tempo_s):
                return True
        except OSError:
            return False

    def evidencia(self, imagem_ou_arquivo: Any, rotulo: str) -> None:
        """Guarda uma evidência: uma imagem (Pillow ou bytes, conferida como as dos passos) ou um arquivo."""
        self._pasta_evidencias.mkdir(parents=True, exist_ok=True)
        indice = len(self.evidencias) + 1
        if isinstance(imagem_ou_arquivo, (str, os.PathLike)):
            origem = Path(imagem_ou_arquivo)
            destino = self._pasta_evidencias / f"{indice:02d}-{origem.name}"
            shutil.copyfile(origem, destino)
        else:
            from .imagens import preparar

            destino = self._pasta_evidencias / f"{indice:02d}-tela.jpg"
            destino.write_bytes(preparar(imagem_ou_arquivo))
        self.evidencias.append({"rotulo": _curto(rotulo), "arquivo": str(destino), "tamanho": destino.stat().st_size})

    def capturar_tela(self, rotulo: str) -> bool:
        """Captura a tela como evidência. Sem sessão com tela (ou sem o Pillow), anota o motivo e devolve ``False``."""
        try:
            from PIL import ImageGrab

            self.evidencia(ImageGrab.grab(all_screens=True), rotulo)
            return True
        except Exception as exc:  # noqa: BLE001 - evidência não decide o teste: o motivo fica anotado
            self.log(f"tela não capturada ({rotulo}): {exc}")
            return False


def endereco_e_porta(endereco: str) -> tuple[str, int]:
    if "://" in endereco:
        partes = urlsplit(endereco)
        return partes.hostname or "", partes.port or (443 if partes.scheme == "https" else 80)
    host, _, porta = endereco.rpartition(":")
    return host, int(porta)


# -- os testes do padrão -------------------------------------------------------------------------------------------

def padrao_python(t: Verificador) -> None:
    pedido = (t.pasta / ".python-version").read_text(encoding="utf-8").strip().splitlines()[0].strip()
    atual = ".".join(str(n) for n in sys.version_info[:3])
    partes = pedido.split(".")
    t.conferir(atual.split(".")[:len(partes)] == partes, f"Python {pedido}", atual)


def padrao_dependencias(t: Verificador) -> None:
    from importlib.metadata import PackageNotFoundError, version

    especificacoes = _dependencias(t.pasta)
    marcadores, conjuntos = _packaging()
    for nome, versoes, marcador in especificacoes:
        if marcador and marcadores is not None and not marcadores(marcador).evaluate():
            continue
        try:
            instalada = version(nome)
        except PackageNotFoundError:
            t.conferir(False, f"{nome}{versoes} instalado", "não instalado", seguir=True)
            continue
        if versoes and conjuntos is not None:
            t.conferir(conjuntos(versoes).contains(instalada, prereleases=True), f"{nome}{versoes}", instalada, seguir=True)
        else:
            t.conferir(True, f"{nome} instalado", instalada, seguir=True)
    if not especificacoes:
        t.conferir(True, "nenhuma dependência declarada", "nenhuma")


def padrao_sdk(t: Verificador) -> None:
    minimo = str((t.manifesto.get("sdk") or {}).get("minimo"))
    t.conferir(_versao(VERSAO_SDK) >= _versao(minimo), f"SDK {minimo} ou mais novo", VERSAO_SDK)


def padrao_entrada(t: Verificador) -> None:
    modulo = str((t.manifesto.get("entrypoint") or {}).get("module"))
    try:
        achado = importlib.util.find_spec(modulo)
    except (ImportError, ValueError) as exc:
        t.conferir(False, f"o módulo {modulo} é encontrado", f"{type(exc).__name__}: {exc}")
        return
    t.conferir(achado is not None, f"o módulo {modulo} é encontrado", achado.origin if achado else "não encontrado")


def padrao_configuracao(t: Verificador) -> None:
    for chave in t._configuracao.chaves:
        campo = next(c for c in t.manifesto["configuracao"] if c.get("chave") == chave)
        if not campo.get("obrigatorio"):
            continue
        origem = t._configuracao.origem(chave)
        t.conferir(origem is not None, f"{chave} com valor", f"definido ({origem})" if origem else "sem valor", seguir=True)


def padrao_acessos(t: Verificador) -> None:
    for endereco in t.manifesto["requisitos"]["acessos"]:
        ok = t.alcanca(endereco)
        t.conferir(ok, f"{endereco} responde", "responde" if ok else "sem resposta (rede, firewall ou endereço)",
                   seguir=True)


PADRAO = [
    ("padrao.python", "Python da versão", padrao_python),
    ("padrao.dependencias", "Bibliotecas instaladas", padrao_dependencias),
    ("padrao.sdk", "SDK do Portal", padrao_sdk),
    ("padrao.entrada", "Início da automação encontrado", padrao_entrada),
    ("padrao.configuracao", "Configuração da máquina", padrao_configuracao),
    ("padrao.acessos", "Endereços que a automação usa", padrao_acessos),
]


def se_aplica(chave: str, pasta: Path, manifesto: dict[str, Any]) -> bool:
    entrada = manifesto.get("entrypoint") if isinstance(manifesto.get("entrypoint"), dict) else {}
    python = entrada.get("type") in TIPOS_PYTHON
    if chave == "padrao.python":
        return python and (pasta / ".python-version").is_file()
    if chave == "padrao.dependencias":
        return python and bool((pasta / "pyproject.toml").is_file() or (pasta / "requirements.txt").is_file())
    if chave == "padrao.sdk":
        return isinstance(manifesto.get("sdk"), dict) and bool(manifesto["sdk"].get("minimo"))
    if chave == "padrao.entrada":
        return python and isinstance(entrada.get("module"), str)
    if chave == "padrao.configuracao":
        return any(isinstance(c, dict) and c.get("obrigatorio") for c in manifesto.get("configuracao") or [])
    if chave == "padrao.acessos":
        requisitos = manifesto.get("requisitos")
        return isinstance(requisitos, dict) and bool(requisitos.get("acessos"))
    return False


# -- rodar ---------------------------------------------------------------------------------------------------------

@dataclass
class Teste:
    chave: str
    nome: str
    funcao: str  # modulo:funcao
    origem: str
    obrigatorio: bool = True
    tempo_limite_s: int = TEMPO_PADRAO_S
    descricao: str | None = None


def testes_do_projeto(pasta: Path, manifesto: dict[str, Any], so: list[str] | None = None) -> list[Teste]:
    lista = [Teste(chave, nome, f"{__name__}:{funcao.__name__}", "padrao", tempo_limite_s=60)
             for chave, nome, funcao in PADRAO if se_aplica(chave, pasta, manifesto)]
    declarados = (manifesto.get("testes") or {}).get("prontidao") if isinstance(manifesto.get("testes"), dict) else None
    for item in declarados or []:
        if isinstance(item, dict) and item.get("chave") and item.get("funcao"):
            lista.append(Teste(str(item["chave"]), str(item.get("nome") or item["chave"]), str(item["funcao"]), "automacao",
                               obrigatorio=item.get("obrigatorio", True) is not False,
                               tempo_limite_s=int(item.get("tempo_limite_s") or TEMPO_PADRAO_S),
                               descricao=item.get("descricao")))
    return [t for t in lista if not so or t.chave in so]


def rodar(pasta: Path, *, so: list[str] | None = None, configuracao: Path | None = None,
          evidencias: Path | None = None) -> dict[str, Any]:
    """Roda os testes de prontidão da pasta e devolve o resultado (o mesmo que ``--json`` imprime)."""
    pasta = pasta.resolve()
    manifesto = ler_manifesto(pasta)
    if manifesto is None:
        raise ManifestoInvalido(f"falta o automation.yaml em {pasta}")
    inicio = time.monotonic()
    iniciado_em = datetime.now(timezone.utc).isoformat()
    evidencias = evidencias or Path(tempfile.mkdtemp(prefix="prontidao-"))
    resultados = [_rodar_um(pasta, teste, configuracao, evidencias / teste.chave)
                  for teste in testes_do_projeto(pasta, manifesto, so)]
    identidade = manifesto.get("automation") if isinstance(manifesto.get("automation"), dict) else manifesto
    obrigatorios = [r for r in resultados if r.obrigatorio]
    pronto = bool(resultados) and all(r.situacao == APROVADO for r in obrigatorios)
    return {
        "automacao": {"id": identidade.get("id"), "version": identidade.get("version")},
        "sdk": VERSAO_SDK,
        "python": ".".join(str(n) for n in sys.version_info[:3]),
        "pronto": pronto,
        "resumo": _resumo(resultados, pronto),
        "iniciado_em": iniciado_em,
        "duracao_ms": int((time.monotonic() - inicio) * 1000),
        "evidencias": str(evidencias),
        "testes": [asdict(r) for r in resultados],
    }


def _rodar_um(pasta: Path, teste: Teste, configuracao: Path | None, evidencias: Path) -> Resultado:
    """Um teste num processo próprio: tempo limite de verdade e nada do teste fica no processo de quem pergunta."""
    base = Resultado(teste.chave, teste.nome, teste.origem, teste.obrigatorio, REPROVADO, descricao=teste.descricao)
    with tempfile.TemporaryDirectory(prefix="prontidao-") as temporaria:
        saida_json = Path(temporaria) / "resultado.json"
        # O processo do teste usa este mesmo SDK (o caminho dele vai explícito: com -I, nada do ambiente entra).
        partida = (f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r}); "
                   f"from {__name__} import _main_do_processo_do_teste as m; sys.exit(m(sys.argv[1:]))")
        comando = [sys.executable, *_opcoes_do_python(), "-c", partida, "--um", teste.funcao, "--pasta", str(pasta),
                   "--saida", str(saida_json), "--evidencias", str(evidencias)]
        if configuracao is not None:
            comando += ["--configuracao", str(configuracao)]
        ambiente = {**os.environ, PASTA_DA_AUTOMACAO: str(pasta), "PYTHONIOENCODING": "utf-8"}
        inicio = time.monotonic()
        try:
            rodada = subprocess.run(comando, cwd=str(pasta), env=ambiente, capture_output=True, timeout=teste.tempo_limite_s,
                                    check=False)
            texto = (rodada.stdout + rodada.stderr).decode("utf-8", errors="replace")
        except subprocess.TimeoutExpired as exc:
            base.duracao_ms = int((time.monotonic() - inicio) * 1000)
            base.erro = f"passou do tempo limite ({teste.tempo_limite_s} s)"
            base.saida = _cauda(((exc.stdout or b"") + (exc.stderr or b"")).decode("utf-8", errors="replace"))
            return base
        base.duracao_ms = int((time.monotonic() - inicio) * 1000)
        base.saida = _cauda(texto) or None
        if not saida_json.is_file():
            base.erro = f"o teste terminou sem resultado (código de saída {rodada.returncode})"
            return base
        dados = json.loads(saida_json.read_text(encoding="utf-8"))
    for campo in ("situacao", "esperado", "obtido", "erro", "conferencias", "mensagens", "evidencias"):
        setattr(base, campo, dados.get(campo, getattr(base, campo)))
    return base


def _opcoes_do_python() -> list[str]:
    """As mesmas opções do Python de quem chama (o Agent roda com -I -B -X utf8)."""
    opcoes = []
    if sys.flags.isolated:
        opcoes.append("-I")
    if sys.flags.dont_write_bytecode:
        opcoes.append("-B")
    if sys.flags.utf8_mode:
        opcoes += ["-X", "utf8"]
    return opcoes


def carregar_funcao(pasta: Path, funcao: str) -> Any:
    """A função de ``modulo:funcao``, procurada na pasta do projeto (raiz, ``application`` e ``src``), como o Agent
    acha o código. Módulo do próprio SDK (``portal_automacoes.``) vem do SDK instalado (0.13.0: as rotinas prontas de
    ``portal_automacoes.dados``)."""
    for base in reversed(BASES_DO_CODIGO):
        raiz = pasta / base if base else pasta
        if raiz.is_dir() and str(raiz) not in sys.path:
            sys.path.insert(0, str(raiz))
    modulo, _, nome = funcao.partition(":")
    return getattr(importlib.import_module(modulo), nome)


def executar_um(funcao: str, pasta: Path, saida: Path, evidencias: Path, configuracao: Path | None) -> None:
    """Dentro do processo do teste: importa a função, roda e grava o resultado em ``saida``."""
    manifesto = ler_manifesto(pasta) or {}
    resultado: dict[str, Any] = {"situacao": REPROVADO}
    t = None
    try:
        t = Verificador(pasta, manifesto, Configuracao(manifesto, arquivo=configuracao), evidencias)
        chamavel = carregar_funcao(pasta, funcao)
        chamavel(t)
        falhas = [c for c in t.conferencias if not c["ok"]]
        if not t.conferencias:
            resultado["erro"] = "o teste terminou sem conferir nada (use t.conferir ou t.nao_verificavel)"
        elif falhas:
            resultado.update(erro=f"{len(falhas)} de {len(t.conferencias)} conferência(s) falharam",
                             esperado=falhas[0]["esperado"], obtido=falhas[0]["obtido"])
        else:
            resultado["situacao"] = APROVADO
    except TesteReprovado:
        falha = t.conferencias[-1] if t and t.conferencias else {}
        resultado.update(esperado=falha.get("esperado"), obtido=falha.get("obtido"), erro="a conferência falhou")
    except NaoVerificavel as exc:
        resultado.update(situacao=NAO_VERIFICAVEL, erro=_curto(str(exc)))
    except ConfiguracaoAusente as exc:
        resultado["erro"] = _curto(str(exc))
    except Exception as exc:  # noqa: BLE001 - erro do teste é resultado do teste
        resultado["erro"] = _curto(f"{type(exc).__name__}: {exc}")
    if t is not None:
        resultado.update(conferencias=t.conferencias, mensagens=t.mensagens, evidencias=t.evidencias)
    saida.write_text(json.dumps(resultado, ensure_ascii=False), encoding="utf-8")


# -- apoio ---------------------------------------------------------------------------------------------------------

def _resumo(resultados: list[Resultado], pronto: bool) -> str:
    if not resultados:
        return "Nenhum teste de prontidão se aplica: declare testes em testes.prontidao do automation.yaml."
    contagem = {s: [r.chave for r in resultados if r.situacao == s] for s in (APROVADO, REPROVADO, NAO_VERIFICAVEL)}
    if pronto:
        texto = f"Pronta: {len(contagem[APROVADO])} de {len(resultados)} teste(s) passaram"
        opcionais = [r.chave for r in resultados if not r.obrigatorio and r.situacao != APROVADO]
        texto += f" (opcionais sem passar: {', '.join(opcionais)})." if opcionais else "."
        if all(r.origem == "padrao" for r in resultados):
            texto += " Só os testes do padrão: a automação não declara testes de prontidão (testes.prontidao)."
        return texto
    partes = []
    if contagem[REPROVADO]:
        partes.append(f"{len(contagem[REPROVADO])} reprovado(s): {', '.join(contagem[REPROVADO])}")
    if contagem[NAO_VERIFICAVEL]:
        partes.append(f"{len(contagem[NAO_VERIFICAVEL])} sem conferência automática: {', '.join(contagem[NAO_VERIFICAVEL])}")
    return "Não pronta: " + "; ".join(partes) + "."


def _dependencias(pasta: Path) -> list[tuple[str, str, str]]:
    """(nome, versões, marcador) das dependências de execução: ``[project] dependencies`` e ``requirements.txt``."""
    linhas: list[str] = []
    pyproject = pasta / "pyproject.toml"
    if pyproject.is_file():
        from .conformidade.projeto import _toml

        projeto = _toml(pyproject.read_text(encoding="utf-8", errors="replace")).get("project") or {}
        linhas += [str(d) for d in projeto.get("dependencies") or []]
    requisitos = pasta / "requirements.txt"
    if requisitos.is_file():
        for linha in requisitos.read_text(encoding="utf-8", errors="replace").splitlines():
            linha = linha.split("#", 1)[0].split(" --hash")[0].strip().rstrip("\\").strip()
            if linha and not linha.startswith("-"):
                linhas.append(linha)
    saida: list[tuple[str, str, str]] = []
    vistos: set[str] = set()
    for linha in linhas:
        requisito, _, marcador = linha.partition(";")
        lido = _REQUISITO.match(requisito)
        if not lido or lido.group(1).lower() in vistos:
            continue
        vistos.add(lido.group(1).lower())
        versoes = lido.group(3).strip().strip("()").strip()
        saida.append((lido.group(1), "" if versoes.startswith("@") else versoes, marcador.strip()))
    return saida


def _packaging() -> tuple[Any, Any]:
    """``Marker`` e ``SpecifierSet`` do packaging (ou o que o pip traz); sem os dois, só confere se está instalado."""
    for base in ("packaging", "pip._vendor.packaging"):
        try:
            marcadores = importlib.import_module(f"{base}.markers").Marker
            conjuntos = importlib.import_module(f"{base}.specifiers").SpecifierSet
            return marcadores, conjuntos
        except ImportError:
            continue
    return None, None


def _versao(texto: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", texto.split("-")[0].split("+")[0])[:3])


def _curto(texto: Any, limite: int = 500) -> str:
    texto = str(texto)
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def _texto(valor: Any) -> str | None:
    return None if valor is None else _curto(valor)


def _cauda(texto: str) -> str:
    texto = texto.strip()
    return texto if len(texto) <= LIMITE_DA_SAIDA else "…" + texto[-LIMITE_DA_SAIDA:]


def formatar(resultado: dict[str, Any]) -> str:
    rotulo = {APROVADO: "OK   ", REPROVADO: "FALHA", NAO_VERIFICAVEL: "MANUAL"}
    a = resultado["automacao"]
    linhas = [f"Prontidão de {a.get('id')} {a.get('version') or ''} (SDK {resultado['sdk']}, Python {resultado['python']})", ""]
    for r in resultado["testes"]:
        opcional = "" if r["obrigatorio"] else " (opcional)"
        linhas.append(f"{rotulo.get(r['situacao'], r['situacao']):6} {r['chave']}: {r['nome']}{opcional}  [{r['duracao_ms']} ms]")
        if r["situacao"] != APROVADO:
            if r.get("esperado") or r.get("obtido"):
                linhas.append(f"       esperado: {r.get('esperado')}; obtido: {r.get('obtido')}")
            if r.get("erro"):
                linhas.append(f"       {r['erro']}")
        for c in r.get("conferencias") or []:
            if not c["ok"] and c["esperado"] != r.get("esperado"):
                linhas.append(f"       também falhou: {c['esperado']} (obtido: {c['obtido']})")
    linhas += ["", resultado["resumo"]]
    return "\n".join(linhas)


def main(pasta: Path, *, em_json: bool = False, so: list[str] | None = None, configuracao: Path | None = None,
         evidencias: Path | None = None) -> int:
    try:
        resultado = rodar(pasta, so=so, configuracao=configuracao, evidencias=evidencias)
    except ManifestoInvalido as exc:
        print(f"Não deu para ler o projeto: {exc}", file=sys.stderr)
        return 2
    texto = json.dumps(resultado, ensure_ascii=False, indent=2) if em_json else formatar(resultado)
    try:
        print(texto)
    except UnicodeEncodeError:  # console antigo do Windows
        print(texto.encode(sys.stdout.encoding or "ascii", errors="replace").decode(sys.stdout.encoding or "ascii"))
    return 0 if resultado["pronto"] else 1


def _main_do_processo_do_teste(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="portal_automacoes.prontidao")
    p.add_argument("--um", required=True)
    p.add_argument("--pasta", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--evidencias", type=Path, required=True)
    p.add_argument("--configuracao", type=Path)
    a = p.parse_args(argv)
    executar_um(a.um, a.pasta, a.saida, a.evidencias, a.configuracao)  # sem --configuracao: PORTAL_CONFIGURACAO_ARQUIVO
    return 0


if __name__ == "__main__":
    sys.exit(_main_do_processo_do_teste(sys.argv[1:]))
