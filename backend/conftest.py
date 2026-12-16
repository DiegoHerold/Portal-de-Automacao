"""Vale para todos os testes do backend (``tests/`` e ``modules/*/tests``).

Nenhum teste grava no armazenamento real do portal. O ``.env`` aponta
``LOCAL_STORAGE_PATH`` para a pasta de dados do portal; alguns testes zeram o cache das
configurações (``get_settings.cache_clear()``) e a instância nova voltaria a ler o ``.env``.
A variável de ambiente vence o ``.env``, então fixá-la aqui, antes de tudo, garante que até
uma instância recriada use a pasta temporária.
"""

from __future__ import annotations

import os
import shutil
import tempfile

_PASTA = tempfile.mkdtemp(prefix="portal_testes_storage_")
os.environ["LOCAL_STORAGE_PATH"] = _PASTA
os.environ["STORAGE_BACKEND"] = "local"
os.environ["PUBLICACAO_RASCUNHOS_PATH"] = os.path.join(_PASTA, "_rascunhos")
# Nem o PyPI (10/12/2026): as wheels das dependências vêm de um índice simulado (rascunhos.ABRIR_INDICE).
os.environ["PYTHON_WHEELS_CACHE_PATH"] = os.path.join(_PASTA, "_wheels")
os.environ["PYTHON_INDICE_URL"] = "https://indice.invalid/simple"
# Nenhum teste manda e-mail de verdade (13/11/2026): o .env tem as credenciais do Graph e o envio
# liga sozinho com elas. Os testes de e-mail usam um carteiro falso injetado.
os.environ["NOTIFICACOES_EMAIL_LIGADO"] = "false"
for _nome in ("GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET", "ENTRA_TENANT_ID", "ENTRA_CLIENT_ID", "ENTRA_CLIENT_SECRET"):
    os.environ[_nome] = ""
# Nem o login Microsoft (27/11/2026): desligado e sem o registro do .env. Os testes que ligam usam
# um provedor simulado (tests/db/microsoft_simulado.py) e nunca chamam login.microsoftonline.com.
os.environ["MICROSOFT_LOGIN_LIGADO"] = "false"
for _nome in ("MICROSOFT_TENANT_ID", "MICROSOFT_LOGIN_CLIENT_ID", "MICROSOFT_LOGIN_CLIENT_SECRET"):
    os.environ[_nome] = ""
# Nem a publicação assinada (27/11/2026): sem o registro "Publicação" nem o Key Vault do .env. Os
# testes que ligam usam a Microsoft e o Key Vault simulados (nunca vault.azure.net).
for _nome in ("MICROSOFT_PUBLICACAO_CLIENT_ID", "MICROSOFT_PUBLICACAO_CLIENT_SECRET", "PUBLICACAO_KEYVAULT_URL",
              "PUBLICACAO_CHAVE_AGENT", "PUBLICACAO_CHAVE_CONTEUDO", "PUBLICACAO_OID_DO_PUBLICADOR"):
    os.environ[_nome] = ""
# O gateway do Agent confere tudo o que manda contra contracts/. Nos testes, saída fora do contrato
# levanta exceção (em produção, o comando vira failed e não sai). Ver gateway/agent_gateway/outbound.py.
os.environ["PORTAL_GATEWAY_SAIDA_ESTRITA"] = "1"
# A chave que assina no Portal e os dumps enviados (15/12/2026) também ficam na pasta dos testes, nunca na real.
os.environ["PORTAL_DATA_DIR"] = os.path.join(_PASTA, "_portal")
os.environ["PUBLICACAO_PASTA_DA_CHAVE"] = ""
os.environ["PUBLICACAO_PROCURAR_DECLARACAO_LOCAL"] = "false"  # nunca a pasta local/ de verdade


def pytest_configure(config) -> None:  # noqa: ARG001
    from infrastructure.config import get_settings

    get_settings.cache_clear()


def pytest_unconfigure(config) -> None:  # noqa: ARG001
    shutil.rmtree(_PASTA, ignore_errors=True)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _memoria_do_github_vazia():
    """A memória curta do GitHub (ADR-077) vive no processo, e os commits baixados ficam 15 min em
    ``<rascunhos>/_commits``: cada teste começa e termina sem nada guardado."""
    from infrastructure.github import cache

    def limpar() -> None:
        cache.limpar()
        shutil.rmtree(os.path.join(os.environ["PUBLICACAO_RASCUNHOS_PATH"], "_commits"), ignore_errors=True)

    limpar()
    yield
    limpar()
