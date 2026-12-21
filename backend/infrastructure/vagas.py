"""Vagas da API: quantas requisições o Portal trata ao mesmo tempo (21/12/2026, ADR-087).

Uma requisição segura a conexão do banco enquanto espera uma thread, e a thread de outra espera uma conexão. Com mais
requisições que conexões, todas esperavam umas pelas outras e a API parava inteira (60 pedidos ao mesmo tempo
bastavam). Com vagas de menos que conexões, sempre sobra conexão para alguém terminar: o que passa da conta espera a
vez na entrada, sem segurar nada.

- A vaga volta quando a resposta começa a sair: as telas ao vivo (SSE) e os downloads não a seguram.
- Não pedem vaga: a rota de saúde e a espera longa do modo direto (``/direto/jobs/proximo``).
- Sem vaga em ``ESPERA_S``: 503 com ``Retry-After``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi.responses import JSONResponse

THREADS = 40  # as threads que o Starlette usa nas rotas síncronas (padrão do AnyIO)
ESPERA_S = 30.0
SEM_VAGA = ("/health", "/direto/jobs/proximo")


def vagas_para(conexoes: int) -> int:
    """Dois terços das conexões (o resto fica para quem precisa de uma segunda, como a auditoria e os avisos, e para os
    Agents), sem passar das threads."""
    return max(1, min(THREADS, conexoes * 2 // 3))


class VagasMiddleware:
    def __init__(self, app: Callable[..., Awaitable[None]], vagas: int, espera_s: float = ESPERA_S) -> None:
        self.app = app
        self.espera_s = espera_s
        self._vagas = asyncio.Semaphore(vagas)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or str(scope.get("path") or "").endswith(SEM_VAGA):
            await self.app(scope, receive, send)
            return
        try:
            await asyncio.wait_for(self._vagas.acquire(), self.espera_s)
        except TimeoutError:
            await JSONResponse(status_code=503, headers={"Retry-After": "5"}, content={
                "code": "PORTAL_OCUPADO", "message": "O Portal está com muitos pedidos agora. Tente de novo em instantes."})(
                scope, receive, send)
            return
        devolvida = False

        def devolver() -> None:
            nonlocal devolvida
            if not devolvida:
                devolvida = True
                self._vagas.release()

        async def enviar(mensagem: dict[str, Any]) -> None:
            if mensagem.get("type") == "http.response.start":
                devolver()
            await send(mensagem)

        try:
            await self.app(scope, receive, enviar)
        finally:
            devolver()
