"""Monta o pacote do eco (e serve de modelo para qualquer automação Python do Portal Biason).

O pacote leva, dentro da assinatura (ADR-035):

- o código (``eco/``) e o ``automation.yaml``;
- ``.python-version``: a versão exata do Python publicado em ``agent/runtimes/python/<versão>/``;
- ``wheels/``: o SDK (com Pillow, para os prints) e cada dependência, ``win_amd64`` para esse Python;
- ``requirements.txt``: cada wheel com a versão e o ``--hash`` (a máquina instala só isso, sem internet).

Uso (o Python do backend tem o pip)::

    backend\\.venv\\Scripts\\python.exe agent\\eco\\montar.py --python 3.13.9 --saida eco-1.0.0.zip

Depois: Automações › Nova versão (o ZIP), e Assinar e publicar. ``--wheels PASTA`` usa wheels já baixadas (sem
internet); sem ela, baixa do PyPI só wheels prontas para Windows x64 e esse Python (nada é compilado).
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
SDK = AQUI.parents[1] / "sdk" / "python"
DATA_FIXA = (1980, 1, 1, 0, 0, 0)
_VERSAO = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")


class Falha(Exception):
    pass


def _pip(*argumentos: str) -> None:
    resultado = subprocess.run([sys.executable, "-m", "pip", *argumentos, "--disable-pip-version-check", "-q"],
                               capture_output=True, text=True, timeout=900)
    if resultado.returncode != 0:
        raise Falha(f"pip {argumentos[0]} falhou: {resultado.stderr.strip()[-800:]}")


def baixar_wheels(destino: Path, versao_do_python: str) -> None:
    """O SDK (montado daqui) e as dependências dele com Pillow, só wheels prontas para Windows x64 e esse Python."""
    destino.mkdir(parents=True, exist_ok=True)
    _pip("wheel", "--no-deps", str(SDK), "-w", str(destino))
    sdk = next(destino.glob("portal_automacoes_sdk-*.whl"))
    menor = "".join(versao_do_python.split(".")[:2])
    _pip("download", f"{sdk}[imagens]", "--dest", str(destino), "--only-binary", ":all:", "--platform", "win_amd64",
         "--python-version", menor, "--implementation", "cp")


def requisitos(wheels: Path) -> str:
    """``nome==versão --hash=sha256:...`` de cada wheel (o pip da máquina instala com ``--require-hashes``)."""
    linhas = []
    for wheel in sorted(wheels.glob("*.whl")):
        nome, versao = wheel.name.split("-")[:2]
        linhas.append(f"{nome.replace('_', '-').lower()}=={versao} --hash=sha256:{hashlib.sha256(wheel.read_bytes()).hexdigest()}")
    if not linhas:
        raise Falha(f"nenhuma wheel em {wheels}")
    return "\n".join(linhas) + "\n"


def montar(saida: Path, versao_do_python: str, wheels: Path | None = None) -> Path:
    """O ZIP do pacote, sempre igual para os mesmos arquivos (ordem e data fixas)."""
    if not _VERSAO.match(versao_do_python):
        raise Falha("--python precisa da versão exata (3.13.9), a mesma de um runtime publicado")
    with tempfile.TemporaryDirectory(prefix="eco-") as temporaria:
        if wheels is None:
            wheels = Path(temporaria) / "wheels"
            baixar_wheels(wheels, versao_do_python)
        arquivos: dict[str, bytes] = {
            "automation.yaml": (AQUI / "automation.yaml").read_bytes(),
            ".python-version": f"{versao_do_python}\n".encode("ascii"),
            "requirements.txt": requisitos(wheels).encode("utf-8"),
        }
        for codigo in sorted((AQUI / "eco").rglob("*.py")):
            arquivos[f"eco/{codigo.relative_to(AQUI / 'eco').as_posix()}"] = codigo.read_bytes()
        for wheel in sorted(wheels.glob("*.whl")):
            arquivos[f"wheels/{wheel.name}"] = wheel.read_bytes()
        saida.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(saida, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zip_:
            for nome in sorted(arquivos):
                info = zipfile.ZipInfo(nome, date_time=DATA_FIXA)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                zip_.writestr(info, arquivos[nome])
    return saida


def main(argumentos: list[str] | None = None) -> int:
    leitor = argparse.ArgumentParser(description="Monta o pacote do eco para o Portal Biason.")
    leitor.add_argument("--python", required=True, help="a versão exata do Python publicado (3.13.9)")
    leitor.add_argument("--saida", type=Path, default=Path("eco-1.0.0.zip"))
    leitor.add_argument("--wheels", type=Path, help="usar estas wheels (sem baixar)")
    args = leitor.parse_args(argumentos)
    try:
        destino = montar(args.saida, args.python, args.wheels)
    except (Falha, OSError, StopIteration) as exc:
        print(f"recusado: {exc}", file=sys.stderr)
        return 1
    print(f"Pacote do eco: {destino} ({destino.stat().st_size // 1024} KB). Envie como versão nova e assine.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
