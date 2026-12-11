"""O registro do Agent é estruturado: todo aviso ou erro leva ``dados`` (o que aconteceu, com quê), não só uma frase.

Lê o código C# do Agent (``agent/src``) e confere cada chamada ``Aviso``/``Erro`` do registro e cada
``Importante(Nivel.Aviso|Nivel.Erro, ...)``. O separador de argumentos entende strings comuns, interpoladas,
verbatim e raw, para uma vírgula dentro de uma mensagem não contar como argumento.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
FONTES = ROOT / "agent" / "src"
CHAMADA = re.compile(r"\b_?[Rr]egistro\w*\??\.(?P<metodo>Aviso|Erro|Importante)\s*\(")


def _pular_string(texto: str, i: int) -> int:
    """``texto[i]`` é o começo de uma string C# (com ``$``/``@`` antes, se houver): devolve o índice logo depois dela."""
    prefixo = ""
    while texto[i] in "$@":
        prefixo += texto[i]
        i += 1
    if texto.startswith('"""', i):
        aspas = 3
        while texto.startswith('"', i + aspas):
            aspas += 1
        fim = texto.index('"' * aspas, i + aspas)
        return fim + aspas
    interpolada = "$" in prefixo
    verbatim = "@" in prefixo
    i += 1
    chaves = 0
    while True:
        c = texto[i]
        if chaves > 0:
            if c == '"':
                i = _pular_string(texto, i)
                continue
            if c == "{":
                chaves += 1
            elif c == "}":
                chaves -= 1
            i += 1
            continue
        if not verbatim and c == "\\":
            i += 2
            continue
        if c == '"':
            if verbatim and texto.startswith('""', i):
                i += 2
                continue
            return i + 1
        if interpolada and c == "{":
            if texto.startswith("{{", i):
                i += 2
                continue
            chaves = 1
        i += 1


def _argumentos(texto: str, abre: int) -> list[str]:
    """Os argumentos de topo da chamada cujo ``(`` está em ``texto[abre]``."""
    profundidade = 0
    inicio = abre + 1
    argumentos: list[str] = []
    i = abre
    while i < len(texto):
        c = texto[i]
        if c in '$@"' and (c == '"' or texto[i + 1 : i + 2] in ('"', "$", "@")):
            i = _pular_string(texto, i)
            continue
        if c == "'":
            i = texto.index("'", i + 2 if texto[i + 1] == "\\" else i + 1) + 1
            continue
        if texto.startswith("//", i):
            i = texto.index("\n", i)
            continue
        if c in "([{":
            profundidade += 1
        elif c in ")]}":
            profundidade -= 1
            if profundidade == 0:
                argumentos.append(texto[inicio:i].strip())
                return [a for a in argumentos if a]
        elif c == "," and profundidade == 1:
            argumentos.append(texto[inicio:i].strip())
            inicio = i + 1
        i += 1
    raise AssertionError("chamada sem fechamento")


def _chamadas_sem_dados() -> list[str]:
    faltando: list[str] = []
    for arquivo in sorted(FONTES.rglob("*.cs")):
        if any(parte in ("bin", "obj") for parte in arquivo.parts):
            continue
        texto = arquivo.read_text(encoding="utf-8-sig")
        for achado in CHAMADA.finditer(texto):
            argumentos = _argumentos(texto, achado.end() - 1)
            metodo = achado.group("metodo")
            if metodo == "Importante":
                if not re.fullmatch(r"Nivel\.(Aviso|Erro)", argumentos[0]):
                    continue
                minimo = 5
            else:
                minimo = 3
            if len(argumentos) < minimo:
                linha = texto.count("\n", 0, achado.start()) + 1
                faltando.append(f"{arquivo.relative_to(ROOT).as_posix()}:{linha}: {metodo}({', '.join(argumentos[:2])}, ...)")
    return faltando


def test_separador_de_argumentos_entende_as_strings_do_csharp() -> None:
    codigo = (
        '_registro.Aviso("a.b", $"x, {f(1, "y, z")} e {{w, v}}", new { a = 1, b = \',\' });'
        ' _registro.Erro("c", @"um ""dois, três""");'
        ' _registro.Aviso("d", """\n  raw, com vírgula\n  """, null);'
    )
    achados = [_argumentos(codigo, m.end() - 1) for m in CHAMADA.finditer(codigo)]
    assert [len(a) for a in achados] == [3, 2, 3]


@pytest.mark.skipif(not FONTES.is_dir(), reason="sem o código do Agent")
def test_todo_aviso_e_erro_do_agent_leva_dados() -> None:
    faltando = _chamadas_sem_dados()
    assert not faltando, "Avisos/erros do Agent sem dados (passe um objeto com o contexto):\n" + "\n".join(faltando)
