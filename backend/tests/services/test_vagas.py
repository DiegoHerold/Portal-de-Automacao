"""As vagas da API (``infrastructure/vagas.py``, ADR-087)."""

from __future__ import annotations

import asyncio
from typing import Any

from infrastructure.vagas import VagasMiddleware, vagas_para


async def _pedir(app: Any, caminho: str = "/api/v1/painel") -> list[dict[str, Any]]:
    saida: list[dict[str, Any]] = []

    async def enviar(mensagem: dict[str, Any]) -> None:
        saida.append(mensagem)

    await app({"type": "http", "path": caminho, "headers": []}, None, enviar)
    return saida


def test_sempre_sobra_conexao_alem_das_vagas() -> None:
    assert vagas_para(60) == 40 and vagas_para(15) == 10 and vagas_para(1) == 1
    assert vagas_para(500) == 40  # nunca mais que as threads


def test_o_excesso_espera_a_vez_e_todos_sao_atendidos() -> None:
    agora, pico = 0, 0

    async def app(scope: Any, receive: Any, send: Any) -> None:
        nonlocal agora, pico
        agora += 1
        pico = max(pico, agora)
        await asyncio.sleep(0.01)
        agora -= 1
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def rodar() -> list[Any]:
        com_vagas = VagasMiddleware(app, vagas=3)
        return await asyncio.gather(*[_pedir(com_vagas) for _ in range(20)])

    respostas = asyncio.run(rodar())
    assert pico == 3 and [r[0]["status"] for r in respostas] == [200] * 20


def test_tela_ao_vivo_devolve_a_vaga_ao_comecar_e_a_saude_nao_pede() -> None:
    async def rodar() -> None:
        solta = asyncio.Event()

        async def app(scope: Any, receive: Any, send: Any) -> None:
            if scope["path"].endswith("/preso"):
                await solta.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            if scope["path"].endswith("/avisos"):
                await solta.wait()

        com_vagas = VagasMiddleware(app, vagas=1, espera_s=0.05)
        ao_vivo = asyncio.create_task(_pedir(com_vagas, "/api/v1/painel/avisos"))
        await asyncio.sleep(0)
        assert (await _pedir(com_vagas))[0]["status"] == 200  # a tela aberta não segura a vaga

        preso = asyncio.create_task(_pedir(com_vagas, "/preso"))
        await asyncio.sleep(0)
        assert (await _pedir(com_vagas, "/api/v1/health"))[0]["status"] == 200
        recusa = await _pedir(com_vagas)
        assert recusa[0]["status"] == 503 and (b"retry-after", b"5") in recusa[0]["headers"]
        solta.set()
        await asyncio.gather(ao_vivo, preso)
        assert (await _pedir(com_vagas))[0]["status"] == 200

    asyncio.run(rodar())


def test_erro_na_rota_devolve_a_vaga() -> None:
    async def app(scope: Any, receive: Any, send: Any) -> None:
        raise RuntimeError("falhou")

    async def rodar() -> list[Any]:
        com_vagas = VagasMiddleware(app, vagas=1, espera_s=0.05)
        return [r for _ in range(3) for r in await asyncio.gather(_pedir(com_vagas), return_exceptions=True)]

    assert all(isinstance(r, RuntimeError) for r in asyncio.run(rodar()))
