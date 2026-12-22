"""Esperar uma pessoa na máquina (0.17.0, ADR-094): pausa ``pessoa`` com prazo e o erro quando ele passa."""

from __future__ import annotations

import pytest

from portal_automacoes import Automacao, ErroFatal, PessoaNaoResolveu
from tests.test_sdk import TransporteMemoria, automacao, transporte  # noqa: F401 - fixtures


def _pausas(transporte: TransporteMemoria) -> list[dict]:
    return [e for e in transporte.recebidos if e["type"].startswith("pausa")]


def test_avisa_com_motivo_orientacao_e_prazo_e_fecha_resolvido(automacao: Automacao, transporte: TransporteMemoria) -> None:
    with automacao as a, a.item("123"), a.aguardar_pessoa("CAPTCHA no gov.br", orientacao="Resolva no Chrome.") as espera:
        assert espera.prazo_s == 600 and not espera.vencida and espera.restante_s > 590
    inicio, fim = _pausas(transporte)
    assert inicio["type"] == "pausa.iniciada" and inicio["payload"] == {
        "motivo": "pessoa", "detalhe": "CAPTCHA no gov.br", "orientacao": "Resolva no Chrome.", "prazo_s": 600, "item": "123"}
    assert fim["payload"] == {"motivo": "pessoa", "item": "123", "resultado": "resolvido"}


def test_prazo_vencido_levanta_erro_fatal_e_fecha_com_prazo(automacao: Automacao, transporte: TransporteMemoria) -> None:
    relogio = [0.0]
    with automacao as a:
        espera = a.aguardar_pessoa("CAPTCHA no gov.br", prazo_s=30)
        espera._relogio, espera._inicio = (lambda: relogio[0]), 0.0
        espera.conferir()
        relogio[0] = 30.0
        with pytest.raises(PessoaNaoResolveu, match="Ninguém resolveu em 30 s: CAPTCHA no gov.br") as erro:
            espera.conferir()
        assert isinstance(erro.value, ErroFatal)
        espera.concluir()  # já fechada: não repete
    assert [p["payload"].get("resultado") for p in _pausas(transporte)] == [None, "prazo"]


def test_outro_erro_dentro_da_espera_fecha_como_desistiu(automacao: Automacao, transporte: TransporteMemoria) -> None:
    with pytest.raises(OSError), automacao as a, a.aguardar_pessoa("CAPTCHA"):
        raise OSError("Chrome fechou")
    assert _pausas(transporte)[-1]["payload"]["resultado"] == "desistiu"


@pytest.mark.parametrize("prazo", [29, 3601, 60.5, True])
def test_prazo_fora_da_faixa_e_recusado(automacao: Automacao, prazo: object) -> None:
    with automacao as a, pytest.raises(ValueError):
        a.aguardar_pessoa("CAPTCHA", prazo_s=prazo)  # type: ignore[arg-type]
