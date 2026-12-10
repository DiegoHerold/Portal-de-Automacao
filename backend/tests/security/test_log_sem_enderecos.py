"""O endereço dos pedidos do httpx nunca vai para o log (10/12/2026): o GitHub redireciona o download do repositório
para o codeload com ``?token=...`` no endereço, e o httpx em INFO escreve o endereço inteiro. Vale para a API, o worker
e o beat do Celery."""

from __future__ import annotations

import logging

import httpx
import pytest

ENDERECO = "https://codeload.github.com/biason/robo/legacy.tar.gz/main?token=TOKEN-DO-CODELOAD-NUNCA-EM-LOG"


@pytest.fixture
def niveis_de_volta():
    antes = {nome: logging.getLogger(nome).level for nome in ("httpx", "httpcore")}
    yield
    for nome, nivel in antes.items():
        logging.getLogger(nome).setLevel(nivel)


def _pedir() -> None:
    with httpx.Client(transport=httpx.MockTransport(lambda pedido: httpx.Response(200))) as cliente:
        cliente.get(ENDERECO)


def test_api_nao_escreve_o_endereco_do_httpx(caplog, niveis_de_volta) -> None:
    from infrastructure.logging import configure_logging

    logging.getLogger("httpx").setLevel(logging.NOTSET)
    caplog.set_level(logging.INFO)
    _pedir()
    assert "TOKEN-DO-CODELOAD" in caplog.text  # sem o ajuste, o httpx escreve o endereço inteiro
    caplog.clear()

    configure_logging()
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING
    _pedir()
    assert "TOKEN-DO-CODELOAD" not in caplog.text


def test_worker_e_beat_nao_escrevem_o_endereco_do_httpx(caplog, niveis_de_volta) -> None:
    from celery.signals import after_setup_logger

    import workers.celery_app  # noqa: F401 - liga o sinal

    logging.getLogger("httpx").setLevel(logging.NOTSET)
    logging.getLogger("httpcore").setLevel(logging.NOTSET)
    # O que o Celery manda depois de configurar o log (worker e beat, com --loglevel=info).
    after_setup_logger.send(sender=None, logger=logging.getLogger(), loglevel=logging.INFO, logfile=None,
                            format="", colorize=False)
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING
    caplog.set_level(logging.INFO)
    _pedir()
    assert "TOKEN-DO-CODELOAD" not in caplog.text
