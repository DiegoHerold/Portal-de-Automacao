"""O SDK Python do repositório (``sdk/python``) usado pelo Portal: o mesmo empacotador e o mesmo validador que rodam
no PC de quem desenvolve (09/12/2026). Como os contratos em ``contracts/``, vem da pasta do projeto, sem instalar.

O Portal só usa as partes que leem arquivos (``portal_automacoes.pacote``, ``portal_automacoes.conformidade``,
``portal_automacoes.requisitos``, que lê a árvore sintática do código, e ``portal_automacoes.dependencias``, que busca
as wheels no índice e só lê o METADATA delas): nenhuma importa nem executa o código da automação ou das dependências.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

PASTA_DO_SDK = Path(__file__).resolve().parents[4] / "sdk" / "python"


def _no_caminho() -> None:
    if str(PASTA_DO_SDK) not in sys.path:
        sys.path.insert(0, str(PASTA_DO_SDK))


def pacote() -> ModuleType:
    _no_caminho()
    from portal_automacoes import pacote as modulo

    return modulo


def conformidade() -> ModuleType:
    _no_caminho()
    from portal_automacoes import conformidade as modulo

    return modulo


def dependencias() -> ModuleType:
    _no_caminho()
    from portal_automacoes import dependencias as modulo

    return modulo


def requisitos() -> ModuleType:
    """A análise do que a automação precisa na máquina (variáveis, segredos, configuração, Python): Agent 0.5.0."""
    _no_caminho()
    from portal_automacoes import requisitos as modulo

    return modulo
