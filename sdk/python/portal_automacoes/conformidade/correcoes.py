"""Correções sem risco: só criam um arquivo que falta ou acrescentam um bloco que não existe no fim do
``automation.yaml``. Nada é apagado nem reescrito; se o YAML deixar de ler depois do acréscimo, volta como estava."""

from __future__ import annotations

import re
import sys
from typing import Callable

from .._versao import VERSAO as VERSAO_SDK
from .achado import Achado
from .projeto import MANIFESTO, Projeto, ler_codigo
from .regras import CHAMADAS_DE_ETAPA, codigo_da_automacao

_VERSAO_PYTHON = re.compile(r"^3\.\d{1,2}$")


def corrigir(projeto: Projeto, achados: list[Achado]) -> list[str]:
    feitas: list[str] = []
    for codigo in dict.fromkeys(a.codigo for a in achados if a.corrigivel):
        correcao = CORRECOES.get(codigo)
        if correcao is not None:
            feita = correcao(projeto)
            if feita:
                feitas.append(feita)
    return feitas


def python_version(projeto: Projeto) -> str | None:
    arquivo = projeto.pasta / ".python-version"
    if arquivo.exists():
        return None
    runtime = (projeto.manifesto or {}).get("runtime")
    pedida = str(runtime.get("version")) if isinstance(runtime, dict) and runtime.get("version") is not None else ""
    atual = f"{sys.version_info.major}.{sys.version_info.minor}"
    curta = pedida if _VERSAO_PYTHON.match(pedida) else atual
    # A máquina instala o Python exato (3.N.M); sem saber o M de outra versão, fica 3.N e o empacotador avisa.
    versao = f"{atual}.{sys.version_info.micro}" if curta == atual else curta
    arquivo.write_text(versao + "\n", encoding="utf-8")
    return f".python-version criado com {versao}"


def sdk_minimo(projeto: Projeto) -> str | None:
    if projeto.manifesto is None or "sdk" in projeto.manifesto:
        return None
    if _acrescentar(projeto, f"# Versão mínima do SDK que esta automação precisa.\nsdk:\n  minimo: {VERSAO_SDK}\n"):
        return f"sdk.minimo: {VERSAO_SDK} acrescentado ao {MANIFESTO}"
    return None


def etapas(projeto: Projeto) -> str | None:
    if projeto.manifesto is None or "etapas" in projeto.manifesto:
        return None
    chaves = list(dict.fromkeys(c.primeiro_texto for c in ler_codigo(projeto).chamadas
                                if c.nome in CHAMADAS_DE_ETAPA and c.primeiro_texto and codigo_da_automacao(c.arquivo, projeto)))
    if not chaves:
        return None
    linhas = ["# Etapas que o código usa (a.etapa): o Portal mostra o nome e mede o tempo de cada uma.", "etapas:"]
    for chave in chaves:
        linhas += [f"- chave: {_yaml_texto(chave)}", f"  nome: {_yaml_texto(chave.replace('_', ' ').capitalize())}"]
    if _acrescentar(projeto, "\n".join(linhas) + "\n"):
        return f"etapas declaradas no {MANIFESTO}: {', '.join(chaves)} (revise os nomes)"
    return None


def _yaml_texto(texto: str) -> str:
    return texto if re.fullmatch(r"[A-Za-z][A-Za-z0-9_ .-]*", texto) else "'" + texto.replace("'", "''") + "'"


def _acrescentar(projeto: Projeto, bloco: str) -> bool:
    """Acrescenta um bloco de topo no fim do automation.yaml; desfaz se o arquivo deixar de ler igual ao de antes."""
    import yaml

    arquivo = projeto.pasta / MANIFESTO
    antes = arquivo.read_bytes()
    texto = antes.decode("utf-8")
    novo = texto + ("" if texto.endswith("\n") or not texto else "\n") + bloco
    try:
        lido = yaml.safe_load(novo)
    except yaml.YAMLError:
        return False
    original = projeto.manifesto or {}
    if not isinstance(lido, dict) or any(lido.get(k) != v for k, v in original.items()):
        return False
    arquivo.write_bytes(novo.encode("utf-8").replace(b"\r\n", b"\n").replace(b"\n", b"\r\n") if b"\r\n" in antes
                        else novo.encode("utf-8"))
    projeto.manifesto = lido
    return True


CORRECOES: dict[str, Callable[[Projeto], str | None]] = {
    "PYTHON_VERSION_AUSENTE": python_version,
    "SDK_SEM_VERSAO_MINIMA": sdk_minimo,
    "ETAPAS_NAO_DECLARADAS": etapas,
}
