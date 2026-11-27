"""Limite de mensagens por conexão do Agent (``limits.json``, bloco ``rate_limit``).

Dois baldes de fichas por conexão: um de mensagens (20/s, rajada 40) e um de bytes (2 MiB/s, rajada
4 MiB). Uma mensagem só entra se couber nos dois; acima disso o gateway responde ``portal.error
RATE_LIMITED`` com ``retry_after_ms`` e a mensagem não é processada (nem entra no inbox).

O contador de recusas derruba a conexão (``portal.disconnect too_many_errors`` e ``4008``) quando o
Agent acumula recusas demais na janela (100 em 60 s).
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable

from gateway.agent_gateway.limits import RateLimit

Relogio = Callable[[], float]
_FOLGA = 1e-6


class TokenBucket:
    """Balde de fichas: enche ``rate`` por segundo até ``capacity``."""

    def __init__(self, capacity: float, rate: float, clock: Relogio) -> None:
        self.capacity = float(capacity)
        self.rate = float(rate)
        self.clock = clock
        self.tokens = float(capacity)
        self.updated = clock()

    def _encher(self) -> None:
        agora = self.clock()
        self.tokens = min(self.capacity, self.tokens + (agora - self.updated) * self.rate)
        self.updated = agora

    def wait_for(self, amount: float) -> float:
        """Segundos até caber ``amount`` (0 se já cabe). Não consome."""
        self._encher()
        if amount <= self.tokens + _FOLGA:  # folga para o arredondamento do relógio em ponto flutuante
            return 0.0
        if amount > self.capacity:
            amount = self.capacity  # nunca cabe inteiro: espera o balde encher
        return (amount - self.tokens) / self.rate

    def take(self, amount: float) -> None:
        self.tokens -= amount


class ConnectionRateLimiter:
    def __init__(self, limit: RateLimit, clock: Relogio = time.monotonic) -> None:
        self.messages = TokenBucket(limit.burst_messages, limit.messages_per_second, clock)
        self.bytes = TokenBucket(limit.burst_bytes, limit.bytes_per_second, clock)

    def admit(self, size_bytes: int) -> int | None:
        """``None``: a mensagem entra (consome dos dois baldes). Senão, quantos ms esperar."""
        espera = max(self.messages.wait_for(1), self.bytes.wait_for(size_bytes))
        if espera > 0:
            return max(1, math.ceil(espera * 1000))
        self.messages.take(1)
        self.bytes.take(size_bytes)
        return None


class RefusalCounter:
    """Recusas (``portal.error``) numa janela deslizante."""

    def __init__(self, count: int, window_seconds: float, clock: Relogio = time.monotonic) -> None:
        self.count = count
        self.window_seconds = window_seconds
        self.clock = clock
        self._recusas: deque[float] = deque()

    def record(self) -> bool:
        """Conta mais uma recusa. ``True`` quando chegou ao limite da janela (derrubar)."""
        agora = self.clock()
        self._recusas.append(agora)
        while self._recusas and agora - self._recusas[0] > self.window_seconds:
            self._recusas.popleft()
        return len(self._recusas) >= self.count
