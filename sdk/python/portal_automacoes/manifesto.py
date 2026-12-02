"""Como a automação inicia, lido do ``automation.yaml`` da pasta dela (modo direto).

Na inscrição (``portal-automacoes inscrever``, rodado na pasta da automação), o SDK lê o ``automation.yaml`` e manda
ao Portal o comando de início, para a tela já mostrar o ``trabalhar`` completo. É o mesmo arquivo que a janela da
máquina usa no modo agente: um ``automation.yaml`` serve aos dois modos.

O comando sai do ``entrypoint``:

- ``python-module`` (``module``): ``python -m <módulo>``;
- ``python-function`` (``module`` e ``function``): ``python -c "import <módulo>; <módulo>.<função>()"``;
- ``powershell-script`` (``path``): ``powershell -NoProfile -ExecutionPolicy Bypass -File <caminho>``;
- ``executable`` (``path``): o caminho.

As entradas (``parametros``) e o item (``itens``) do mesmo arquivo vão ao Portal como declaração
(``declaracao_do_manifesto``): na inscrição e sempre que o ``trabalhar`` começa a receber jobs.

Para iniciar de outro jeito no modo direto, ``direto: {comando: "..."}`` vale no lugar do ``entrypoint``. O Portal só
mostra o comando: quem roda é a máquina, com o que está nela (o Portal nunca manda linha de comando).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

ARQUIVO = "automation.yaml"
LIMITE = 500
_MODULO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_FUNCAO = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ManifestoInvalido(ValueError):
    """O ``automation.yaml`` existe, mas não dá para tirar dele como a automação inicia."""


def _aspas(parte: str) -> str:
    return f'"{parte}"' if " " in parte else parte


def _caminho(valor: Any, tipo: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise ManifestoInvalido(f"entrypoint {tipo} sem path")
    caminho = valor.strip().replace("/", "\\")
    if Path(caminho).is_absolute() or ".." in Path(caminho).parts:
        raise ManifestoInvalido("entrypoint.path deve ser relativo à pasta da automação")
    return caminho if "\\" in caminho else f".\\{caminho}"


def comando_do_manifesto(dados: Any) -> str:
    """O comando de início (texto de uma linha), a partir do manifesto já lido."""
    if not isinstance(dados, dict):
        raise ManifestoInvalido("o automation.yaml precisa ser um objeto")
    direto = dados.get("direto")
    if isinstance(direto, dict) and direto.get("comando") is not None:
        comando = direto["comando"]
        if not isinstance(comando, str) or not comando.strip():
            raise ManifestoInvalido("direto.comando precisa ser um texto")
        texto = comando.strip()
    else:
        entrada = dados.get("entrypoint")
        if not isinstance(entrada, dict):
            raise ManifestoInvalido("falta o entrypoint (ou direto.comando)")
        tipo = entrada.get("type")
        modulo = entrada.get("module")
        if tipo in ("python-module", "python-function"):
            if not isinstance(modulo, str) or not _MODULO.match(modulo):
                raise ManifestoInvalido(f"entrypoint {tipo} sem um module válido")
            if tipo == "python-module":
                texto = f"python -m {modulo}"
            else:
                funcao = entrada.get("function") or entrada.get("callable")
                if not isinstance(funcao, str) or not _FUNCAO.match(funcao):
                    raise ManifestoInvalido("entrypoint python-function sem uma function válida")
                texto = f'python -c "import {modulo}; {modulo}.{funcao}()"'
        elif tipo == "powershell-script":
            texto = f"powershell -NoProfile -ExecutionPolicy Bypass -File {_aspas(_caminho(entrada.get('path'), tipo))}"
        elif tipo == "executable":
            texto = _aspas(_caminho(entrada.get("path"), tipo))
        else:
            raise ManifestoInvalido(f"entrypoint {tipo!r} não tem comando no modo direto: use direto.comando")
    if len(texto) > LIMITE or any(ord(c) < 32 or ord(c) == 127 for c in texto):
        raise ManifestoInvalido(f"o comando de início precisa ser uma linha de até {LIMITE} caracteres")
    return texto


def ler_manifesto(pasta: Path | str | None = None) -> dict[str, Any] | None:
    """O ``automation.yaml`` de ``pasta`` (padrão: a pasta atual) já lido; sem o arquivo, ``None``."""
    arquivo = Path(pasta or ".") / ARQUIVO
    if not arquivo.is_file():
        return None
    try:
        import yaml  # extra "direto" do SDK
    except ImportError as exc:
        raise ManifestoInvalido("falta o PyYAML para ler o automation.yaml: instale o SDK com [direto]") from exc
    try:
        dados = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ManifestoInvalido(f"não deu para ler o {ARQUIVO}: {exc}") from exc
    if not isinstance(dados, dict):
        raise ManifestoInvalido("o automation.yaml precisa ser um objeto")
    return dados


def comando_de_inicio(pasta: Path | str | None = None) -> str | None:
    """O comando de início do ``automation.yaml`` de ``pasta`` (padrão: a pasta atual); sem o arquivo, ``None``."""
    dados = ler_manifesto(pasta)
    return None if dados is None else comando_do_manifesto(dados)


def declaracao_do_manifesto(dados: dict[str, Any]) -> dict[str, Any] | None:
    """O que a automação pede para executar (``parametros``) e o que é um item dela (``itens``), do jeito que estão no
    manifesto, para ``Instancia.declarar``. Quem confere é o Portal (os ``atributos`` do item vão em JSON Schema,
    como na pasta local). Sem nenhum dos dois, ``None``. A tabela de itens não vem daqui: é da automação."""
    saida: dict[str, Any] = {}
    if isinstance(dados.get("parametros"), list):
        saida["parametros"] = dados["parametros"]
    if isinstance(dados.get("itens"), dict):
        saida["itens"] = dados["itens"]
    if not saida:
        return None
    automacao = dados.get("automation")
    if isinstance(automacao, dict) and automacao.get("version") is not None:
        saida["versao"] = str(automacao["version"])
    return saida


def declaracao_da_pasta(pasta: Path | str | None = None) -> dict[str, Any] | None:
    """``declaracao_do_manifesto`` do ``automation.yaml`` de ``pasta``; sem o arquivo ou sem entradas, ``None``."""
    dados = ler_manifesto(pasta)
    return None if dados is None else declaracao_do_manifesto(dados)
