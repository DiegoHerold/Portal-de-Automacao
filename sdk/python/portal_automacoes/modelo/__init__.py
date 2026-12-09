"""``portal-automacoes nova``: cria o projeto de uma automação já no padrão do Portal.

    portal-automacoes nova minha_automacao --nome "Minha automação" --item Empresa --modo tela

O projeto sai com o ``automation.yaml`` (contrato 1.2), o código no lote padrão do SDK, um teste de prontidão, o ``pyproject.toml`` com o SDK,
o ``.python-version``, testes que rodam sem o Portal, um job de exemplo e a documentação das etapas. Ele passa no
``portal-automacoes validar`` e no ``portal-automacoes testar --rodar`` como sai daqui: é o ponto de partida, e a
automação de verdade troca o miolo de ``processar``.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from importlib import resources
from pathlib import Path
from string import Template

from .._versao import VERSAO as VERSAO_SDK

MODOS = ("segundo_plano", "tela", "navegador")
_PACOTE = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
_CHAVE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")  # a mesma do Portal (AutomationKey)
# Modelo -> onde vai no projeto (``{pacote}`` vira o nome do pacote).
ARQUIVOS = {
    "automation.yaml.tmpl": "automation.yaml",
    "pyproject.toml.tmpl": "pyproject.toml",
    "README.md.tmpl": "README.md",
    "principal.py.tmpl": "{pacote}/principal.py",
    "prontidao.py.tmpl": "{pacote}/prontidao.py",
    "test_principal.py.tmpl": "tests/test_principal.py",
    "etapas.md.tmpl": "docs/etapas.md",
}
GITIGNORE = """.venv/
__pycache__/
*.egg-info/
build/
dist/
.env
dados/
execucoes/
"""


class ModeloInvalido(ValueError):
    pass


def nome_do_pacote(texto: str) -> str:
    """``Integração Contábil`` -> ``integracao_contabil`` (sem acento, minúsculas, ``_`` no lugar do resto)."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    pacote = re.sub(r"[^a-z0-9_]+", "_", sem_acento.strip().lower()).strip("_")
    pacote = re.sub(r"_+", "_", pacote)
    if pacote and pacote[0].isdigit():
        pacote = f"automacao_{pacote}"
    return pacote


def criar(pasta: Path, *, nome: str | None = None, id_: str | None = None, item: str = "Item",
          modo: str = "segundo_plano", descricao: str | None = None, python: str | None = None) -> list[Path]:
    """Cria o projeto em ``pasta`` (que não pode ter arquivos). Devolve os arquivos criados."""
    pasta = Path(pasta)
    if pasta.exists() and any(pasta.iterdir()):
        raise ModeloInvalido(f"a pasta {pasta} já tem arquivos: escolha uma pasta nova")
    pacote = nome_do_pacote(pasta.resolve().name)
    if not _PACOTE.match(pacote):
        raise ModeloInvalido(f"o nome da pasta não dá um pacote Python válido ({pacote!r}): use letras, números e _")
    chave = id_ or pacote
    if not _CHAVE.match(chave):
        raise ModeloInvalido(f"id inválido ({chave!r}): minúsculas, números e . _ - (ex.: dominio.folha)")
    if modo not in MODOS:
        raise ModeloInvalido(f"modo inválido ({modo!r}): use {', '.join(MODOS)}")
    atual = f"{sys.version_info.major}.{sys.version_info.minor}"
    python = python or atual
    if not re.fullmatch(r"3\.\d{1,2}(\.\d{1,3})?", python):
        raise ModeloInvalido(f"versão do Python inválida ({python!r}): use 3.N.M (ex.: 3.12.10) ou 3.N")
    # A máquina instala o Python exato do .python-version (a assinatura exige 3.N.M); o runtime.version fica 3.N.
    curta = ".".join(python.split(".")[:2])
    exata = python if python.count(".") == 2 else (f"{atual}.{sys.version_info.micro}" if curta == atual else python)
    nome = (nome or pacote.replace("_", " ").capitalize()).strip()
    valores = {
        "id": chave, "nome": _yaml(nome), "descricao": _yaml(descricao or f"{nome}, item por item."), "item": _yaml(item),
        "item_minusculo": item.lower(), "modo": modo, "pacote": pacote, "distribuicao": pacote.replace("_", "-"),
        "python": curta, "versao_sdk": VERSAO_SDK,
    }
    criados: list[Path] = []
    modelos = resources.files(__name__)
    for modelo, destino in ARQUIVOS.items():
        texto = Template(modelos.joinpath(modelo).read_text(encoding="utf-8"))
        # No YAML, os textos vão com aspas quando precisam; no resto, o texto puro.
        conteudo = texto.substitute(valores if modelo.endswith(".yaml.tmpl") else
                                    {**valores, "nome": nome, "descricao": descricao or f"{nome}, item por item.",
                                     "item": item})
        criados.append(_gravar(pasta / destino.format(pacote=pacote), conteudo))
    criados.append(_gravar(pasta / pacote / "__init__.py", f'"""{nome}."""\n'))
    criados.append(_gravar(pasta / ".python-version", exata + "\n"))
    criados.append(_gravar(pasta / ".gitignore", GITIGNORE))
    job = {"parametros": {"competencia": "11/2026"}, "itens": [
        {"chave": "1", "rotulo": f"{item} de exemplo", "atributos": {"codigo": "1", "ativo": True}},
        {"chave": "2", "rotulo": f"{item} inativo", "atributos": {"codigo": "2", "ativo": False}},
    ]}
    criados.append(_gravar(pasta / "tests" / "job_exemplo.json", json.dumps(job, ensure_ascii=False, indent=2) + "\n"))
    return criados


def _yaml(texto: str) -> str:
    """Um texto como valor YAML de uma linha: com aspas simples quando tem algo que o YAML leria diferente."""
    texto = " ".join(texto.split())
    if re.fullmatch(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9 ,.()/-]*", texto) and not texto.endswith(":"):
        return texto
    return "'" + texto.replace("'", "''") + "'"


def _gravar(caminho: Path, conteudo: str) -> Path:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo, encoding="utf-8", newline="\n")
    return caminho


def main(pasta: Path, **opcoes: str | None) -> int:
    try:
        criados = criar(pasta, **{k: v for k, v in opcoes.items() if v is not None})
    except ModeloInvalido as exc:
        print(exc, file=sys.stderr)
        return 2
    raiz = Path(pasta)
    print(f"Automação criada em {raiz.resolve()}:")
    for arquivo in criados:
        print(f"  {arquivo.relative_to(raiz).as_posix()}")
    print("\nPróximos passos:\n"
          f"  cd {raiz}\n"
          "  portal-automacoes validar\n"
          "  portal-automacoes testar --rodar\n"
          f"Depois, troque o miolo de processar() em {nome_do_pacote(raiz.resolve().name)}/principal.py e declare as "
          "etapas de verdade no automation.yaml.")
    return 0
