"""Regras dos comandos do Portal para o Agent (sem banco)."""

from __future__ import annotations

import pytest

from modules.fleet.domain import comandos


def test_reenvio_com_espera_crescente_e_variacao() -> None:
    sem_variacao = [comandos.espera_de_reenvio(n, sorteio=lambda a, b: 1.0) for n in range(1, 8)]
    assert sem_variacao == [5, 10, 20, 40, 60, 60, 60]
    for entrega in range(1, 8):
        base = comandos.ESPERAS_DE_REENVIO_S[min(entrega, 5) - 1]
        espera = comandos.espera_de_reenvio(entrega)
        assert base * 0.8 <= espera <= base * 1.2


def test_oferta_commit_e_cancelamento_ficam_presos_a_instancia() -> None:
    assert {"execution.offer", "execution.commit", "execution.cancel"} == comandos.COMANDOS_PRESOS_A_INSTANCIA
    assert comandos.preso_a_instancia("execution.offer")
    assert not comandos.preso_a_instancia("agent.configuration.update")


@pytest.mark.parametrize(("atual", "confirmacao", "novo"), [
    ("pending", "received", "acknowledged"),
    ("sent", "received", "acknowledged"),
    ("acknowledged", "received", None),
    ("sent", "completed", "acknowledged"),
    ("acknowledged", "completed", "acknowledged"),
    ("sent", "rejected", "failed"),
    ("acknowledged", "failed", "failed"),
    ("expired", "received", None),
    ("cancelled", "completed", None),
    ("failed", "rejected", None),
])
def test_confirmacao_nao_reabre_comando_encerrado(atual: str, confirmacao: str, novo: str | None) -> None:
    assert comandos.estado_depois_da_confirmacao(atual, confirmacao) == novo


def test_confirmacao_desconhecida() -> None:
    with pytest.raises(ValueError):
        comandos.estado_depois_da_confirmacao("sent", "accepted")
