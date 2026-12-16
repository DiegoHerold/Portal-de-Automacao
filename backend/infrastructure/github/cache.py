"""Memória curta das respostas do GitHub (16/12/2026, ADR-077).

O assistente de publicação pergunta ao GitHub a mesma coisa várias vezes (voltar um passo, trocar o ramo e
voltar, abrir de novo a tela): cada pergunta leva de 0,3 a 1,6 s. Aqui fica a resposta por pouco tempo:

- o que muda (repositórios, ramos, tags, o commit mais novo de um ramo) vive segundos ou poucos minutos, e a tela
  tem "Atualizar" para pular a memória (depois de um push, por exemplo);
- o que não muda (a árvore e os arquivos de um commit exato, pelo hash) vive até uma hora.

A chave leva uma impressão da credencial (sha256 do token ou o id da instalação), nunca o token: duas conexões
não veem a memória uma da outra. Fica só na memória deste processo, com limite de entradas; nada vai para disco,
log ou navegador. Os testes chamam ``limpar()``.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any, TypeVar

T = TypeVar("T")

# Quanto vive cada tipo de resposta (segundos).
REPOSITORIOS = 120
RAMOS = 60
TAGS = 60
COMMIT_DA_REFERENCIA = 20
DO_COMMIT = 3600  # árvore e arquivos de um commit exato: não mudam

MAXIMO_DE_ENTRADAS = 512

_lock = threading.Lock()
_entradas: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
# Uma pergunta em andamento por chave: duas abas pedindo o mesmo esperam a mesma resposta.
_em_andamento: dict[Hashable, threading.Event] = {}


def impressao(cred: Any) -> str:
    """Identifica a credencial sem guardá-la: sha256 do token (16 caracteres) ou o id da instalação."""
    token = getattr(cred, "token", None)
    if token:
        return "t:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]
    instalacao = getattr(cred, "installation_id", None)
    return f"i:{instalacao if instalacao is not None else cred}"


def lembrar(chave: Hashable, validade: float, buscar: Callable[[], T], *, atualizar: bool = False) -> T:
    """A resposta guardada de ``chave`` ou, vencida (ou ``atualizar``), a de ``buscar()``, guardada por ``validade`` s.
    Erros não são guardados: a próxima pergunta tenta de novo."""
    while True:
        with _lock:
            agora = time.monotonic()
            guardada = _entradas.get(chave)
            if guardada and not atualizar and guardada[0] > agora:
                _entradas.move_to_end(chave)
                return guardada[1]
            esperando = _em_andamento.get(chave)
            if esperando is None:
                _em_andamento[chave] = threading.Event()
                break
        # Outra thread já está perguntando: espera a resposta dela (ou o erro) e olha de novo.
        esperando.wait(timeout=60)
        atualizar = False
    try:
        valor = buscar()
    except BaseException:
        with _lock:
            _em_andamento.pop(chave).set()
        raise
    with _lock:
        _entradas[chave] = (time.monotonic() + validade, valor)
        _entradas.move_to_end(chave)
        while len(_entradas) > MAXIMO_DE_ENTRADAS:
            _entradas.popitem(last=False)
        _em_andamento.pop(chave).set()
    return valor


def esquecer(prefixo: tuple[Any, ...]) -> None:
    """Apaga as entradas cuja chave começa por ``prefixo`` (ex.: tudo de uma conexão que trocou o token)."""
    with _lock:
        for chave in [c for c in _entradas if isinstance(c, tuple) and c[: len(prefixo)] == prefixo]:
            del _entradas[chave]


def limpar() -> None:
    with _lock:
        _entradas.clear()
