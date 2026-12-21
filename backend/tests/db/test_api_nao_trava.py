"""O Portal de verdade com muito mais pedidos juntos do que conexões com o banco (21/12/2026, ADR-087): antes, 60 pedidos
paravam a API inteira, até a rota de saúde."""

from __future__ import annotations

import asyncio
import time

import httpx

from tests.db.portal_real import contexto_tls, entrar

ROTAS = ("/api/v1/painel", "/api/v1/historico", "/api/v1/notificacoes", "/api/v1/painel/recentes")


def test_muitos_pedidos_ao_mesmo_tempo_nao_param_a_api(portal_real, sessao) -> None:
    pessoa = entrar(portal_real, sessao, '{"painel": "ver", "historico": "ver", "automacoes": "ver"}')
    cabecalhos = {"Authorization": pessoa.headers["Authorization"]}

    async def rodar() -> tuple[list[int], list[float]]:
        limites = httpx.Limits(max_connections=None)
        async with httpx.AsyncClient(base_url=portal_real.url, verify=contexto_tls(portal_real.ca), timeout=60,
                                     limits=limites, trust_env=False) as cliente:
            pedidos = asyncio.gather(
                *[cliente.get(ROTAS[i % len(ROTAS)], headers=cabecalhos) for i in range(120)],
                *[cliente.post("/api/v1/direto/sessao/desafio", json={"instancia_id": "nao-existe"}) for _ in range(20)])
            saude = []
            while not pedidos.done():
                inicio = time.monotonic()
                assert (await cliente.get("/api/v1/health")).status_code == 200
                saude.append(time.monotonic() - inicio)
                await asyncio.sleep(0.1)
            return [r.status_code for r in await pedidos], saude

    codigos, saude = asyncio.run(rodar())
    assert codigos == [200] * 120 + [401] * 20
    assert max(saude) < 10, saude
