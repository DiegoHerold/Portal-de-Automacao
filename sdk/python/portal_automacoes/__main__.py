"""``python -m portal_automacoes <comando>``: o mesmo que o ``portal-automacoes`` da linha de comando. O Agent usa
esta forma (com o Python do ambiente da versão), porque não depende do executável do venv."""

import sys

from .trabalhador import main

sys.exit(main())
