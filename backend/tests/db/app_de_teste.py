"""Só para os testes de ponta a ponta (``tests/db/portal_real.py``): o Portal de verdade (``main:app``)
com a raiz de confiança DE TESTE (``PORTAL_TESTES_RAIZ``, arquivo temporário do ``tests/db/conftest.py``)
no lugar de ``contracts/release/v1/raiz/raiz.pem``, que ainda não existe. Nada mais muda: o código de
produção não lê essa variável."""

from __future__ import annotations

import os
from pathlib import Path

from modules.shared.infrastructure import confianca

confianca.CAMINHO_RAIZ = Path(os.environ["PORTAL_TESTES_RAIZ"])

from main import app  # noqa: E402

__all__ = ["app"]
