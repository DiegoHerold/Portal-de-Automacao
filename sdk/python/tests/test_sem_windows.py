"""O SDK carrega sem os módulos que só existem no Windows (``_winapi`` e ``msvcrt``): no Linux valem o modo direto e o
desligado (docs/automacao-no-linux.md). Antes, ``import portal_automacoes`` falhava fora do Windows."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ_SDK = Path(__file__).resolve().parents[1]

SEM_WINDOWS = """
import sys
# A biblioteca padrão do Windows usa _winapi por dentro (subprocess): carrega antes de bloquear. Depois disso, um
# "import _winapi" do SDK levanta ImportError, como no Linux.
import mimetypes, shutil, sqlite3, ssl, subprocess, tempfile, threading, urllib.request
sys.modules["_winapi"] = None
sys.modules["msvcrt"] = None
sys.path.insert(0, sys.argv[1])
import portal_automacoes
from portal_automacoes import Automacao
with Automacao.conectar(ambiente={"PORTAL_MODO": "desligado", "PORTAL_FILA_DIR": sys.argv[2]}) as a:
    with a.item("1"):
        a.log("sem windows")
print("ok", a.modo)
"""


def test_o_sdk_carrega_e_roda_desligado_sem_os_modulos_do_windows(tmp_path) -> None:
    feito = subprocess.run([sys.executable, "-c", SEM_WINDOWS, str(RAIZ_SDK), str(tmp_path)], capture_output=True,
                           text=True, timeout=60)
    assert feito.returncode == 0, feito.stderr
    assert feito.stdout.strip() == "ok desligado"
