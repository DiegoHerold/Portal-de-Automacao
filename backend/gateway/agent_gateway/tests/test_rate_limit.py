"""Limite de mensagens por conexão e contador de recusas, com relógio falso."""

from __future__ import annotations

from gateway.agent_gateway.limits import RateLimit, load_gateway_limits
from gateway.agent_gateway.rate_limit import ConnectionRateLimiter, RefusalCounter


class Relogio:
    def __init__(self) -> None:
        self.agora = 1000.0

    def __call__(self) -> float:
        return self.agora


def test_rajada_de_mensagens_e_depois_a_taxa() -> None:
    relogio = Relogio()
    limite = ConnectionRateLimiter(RateLimit(messages_per_second=20, burst_messages=40, bytes_per_second=2 * 1024 * 1024,
                                             burst_bytes=4 * 1024 * 1024), clock=relogio)
    assert all(limite.admit(100) is None for _ in range(40))
    espera = limite.admit(100)
    assert espera is not None and 1 <= espera <= 50  # uma ficha volta em 50 ms
    relogio.agora += 0.05
    assert limite.admit(100) is None
    assert limite.admit(100) is not None


def test_limite_de_bytes_por_segundo() -> None:
    relogio = Relogio()
    limite = ConnectionRateLimiter(RateLimit(messages_per_second=1000, burst_messages=1000, bytes_per_second=1_000_000,
                                             burst_bytes=2_000_000), clock=relogio)
    assert limite.admit(1_000_000) is None
    assert limite.admit(1_000_000) is None
    espera = limite.admit(500_000)
    assert espera == 500  # meio segundo para entrar 500 KB a 1 MB/s
    relogio.agora += 0.5
    assert limite.admit(500_000) is None


def test_recusa_nao_consome_ficha() -> None:
    relogio = Relogio()
    limite = ConnectionRateLimiter(RateLimit(messages_per_second=1, burst_messages=1, bytes_per_second=10, burst_bytes=10),
                                   clock=relogio)
    assert limite.admit(5) is None
    assert limite.admit(10) is not None  # bytes não cabem: nada é consumido
    relogio.agora += 1
    assert limite.admit(10) is None


def test_recusas_demais_na_janela() -> None:
    relogio = Relogio()
    recusas = RefusalCounter(count=100, window_seconds=60, clock=relogio)
    for _ in range(99):
        assert recusas.record() is False
        relogio.agora += 0.5
    relogio.agora += 20  # as primeiras saem da janela de 60 s
    assert recusas.record() is False
    for _ in range(60):
        recusas.record()
    assert recusas.record() is True


def test_limites_do_gateway_vem_do_contrato() -> None:
    limites = load_gateway_limits()
    assert limites.rate_limit == RateLimit(20, 40, 2_097_152, 4_194_304)
    assert (limites.refusals_before_disconnect, limites.refusals_window_seconds) == (100, 60)
    assert limites.message_limit("execution.event.batch") == 1_000_000
    assert limites.message_limit("agent.heartbeat") == 24_576
