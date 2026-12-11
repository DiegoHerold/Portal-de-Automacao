"""Um erro interno (500) responde só com o ``correlation_id`` e registra o mesmo id com o erro, para o suporte achar."""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.errors import install_error_handlers


def test_erro_interno_sai_no_registro_com_o_correlation_id(caplog: pytest.LogCaptureFixture) -> None:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/quebra")
    def quebra() -> None:
        raise RuntimeError("detalhe que não vai para a resposta")

    with caplog.at_level(logging.ERROR, logger="portal.api"):
        resposta = TestClient(app, raise_server_exceptions=False).get("/quebra", headers={"x-correlation-id": "corr_teste"})

    assert resposta.status_code == 500
    corpo = resposta.json()["error"]
    assert corpo["code"] == "INTERNAL_ERROR"
    assert corpo["correlation_id"] == "corr_teste"
    assert "detalhe" not in resposta.text

    registro = [r for r in caplog.records if r.name == "portal.api"]
    assert len(registro) == 1
    assert "corr_teste" in registro[0].getMessage()
    assert "GET /quebra" in registro[0].getMessage()
    assert registro[0].exc_info is not None
