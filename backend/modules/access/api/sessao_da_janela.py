"""Sessão da janela da máquina (Fase 5c, ADR-041): só aquela máquina, negado por padrão.

O login feito na janela do Portal Biason (senha, código ou a conta do Windows) sai com o claim ``janela`` = o
``agent_id`` da máquina. Esta sessão **não** é a do Portal: o filtro abaixo, na entrada da API (antes de qualquer rota,
inclusive as telas ao vivo), deixa passar só uma lista fechada de rotas, e nas que são de uma automação ou de uma
execução confere que ela é desta máquina. Fora disso, 403. Assim a janela reaproveita as telas do Portal (executar,
acompanhar, parar, continuar) sem dar acesso a outras automações, máquinas ou telas.

Pedir menos permissão nunca amplia nada: o claim só restringe a sessão de quem já provou quem é.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

from jose import JWTError
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from infrastructure.config import get_settings

MENSAGEM = "Esta sessão é só da janela desta máquina: abra o Portal no navegador para o resto."

# (métodos, caminho sem o prefixo /api/v1, o que conferir). O que conferir: None (só a pessoa), "agent" (o agent da
# rota é o da sessão), "automacao" (a automação roda nesta máquina) ou "execucao" (a execução é desta máquina).
REGRAS: tuple[tuple[frozenset[str], re.Pattern[str], str | None], ...] = tuple(
    (frozenset(metodos.split("|")), re.compile(caminho), conferir) for metodos, caminho, conferir in (
        ("GET", r"^/auth/me$", None),
        ("POST", r"^/auth/logout$", None),
        ("GET", r"^/auth/opcoes$", None),
        ("POST", r"^/auth/janela/(?:renovar|esquecer)$", None),
        ("GET|POST|DELETE", r"^/janela/(?P<agent>[^/]+)(?:/.*)?$", "agent"),
        ("GET", r"^/automations/(?P<automacao>\d+)/formulario$", "automacao"),
        ("GET", r"^/automations/(?P<automacao>\d+)/itens$", "automacao"),
        ("POST", r"^/automations/(?P<automacao>\d+)/itens/pedir-execucao$", "automacao"),
        ("GET", r"^/execucoes/(?P<execucao>[\w-]+)/(?:acompanhar|logs|avisos)$", "execucao"),
        ("GET", r"^/execucoes/(?P<execucao>[\w-]+)/imagens/[\w.-]+$", "execucao"),
        ("POST", r"^/fila/execucoes/(?P<execucao>[\w-]+)/(?:parar|encerrar)$", "execucao"),
        ("GET|POST", r"^/fila/execucoes/(?P<execucao>[\w-]+)/continuar$", "execucao"),
        ("GET", r"^/painel/avisos$", None),
    )
)


def claim_da_janela(autorizacao: str | None) -> str | None:
    """O ``agent_id`` da sessão da janela, ou ``None`` (sessão do Portal, conta de serviço, sem token)."""
    if not autorizacao or not autorizacao.lower().startswith("bearer "):
        return None
    from modules.access.infrastructure.authentication.tokens import JwtTokenIssuer

    try:
        payload = JwtTokenIssuer().decode_access_token(autorizacao[7:].strip())
    except (JWTError, ValueError):
        return None  # token que não é JWT (conta de serviço) ou inválido: a rota decide
    janela = payload.get("janela")
    return str(janela) if janela else None


def maquina_do_agent(db: Any, agent_id: str) -> str | None:
    return db.execute(text("SELECT machine_id FROM agents WHERE id = :a AND revoked_at IS NULL"), {"a": agent_id}).scalar()


def automacao_da_maquina(db: Any, machine_id: str, automation_id: int) -> bool:
    from modules.telemetry.api.janela import roda_local_na_maquina, roda_na_maquina

    return roda_na_maquina(db, machine_id, automation_id) or roda_local_na_maquina(db, machine_id, automation_id)


def execucao_da_maquina(db: Any, machine_id: str, execution_id: str) -> bool:
    """A execução é desta máquina: um job dela é preso a esta máquina ou uma tentativa rodou aqui."""
    return bool(db.execute(text(
        "SELECT 1 FROM task_executions t WHERE t.execution_id = :e AND (t.required_machine_id = :m OR EXISTS ("
        " SELECT 1 FROM execution_attempts a WHERE a.task_execution_id = t.id AND a.machine_id = :m)) LIMIT 1"),
        {"e": execution_id, "m": machine_id}).scalar())


def permitido(db: Any, agent_id: str, metodo: str, caminho: str) -> bool:
    for metodos, padrao, conferir in REGRAS:
        achou = padrao.match(caminho)
        if not achou or metodo not in metodos:
            continue
        if conferir is None:
            return True
        if conferir == "agent":
            return achou.group("agent") == agent_id
        maquina = maquina_do_agent(db, agent_id)
        if maquina is None:
            return False
        if conferir == "automacao":
            return automacao_da_maquina(db, maquina, int(achou.group("automacao")))
        return execucao_da_maquina(db, maquina, achou.group("execucao"))
    return False


class SessaoDaJanelaMiddleware:
    """Filtro ASGI (HTTP e as telas ao vivo): sessão da janela só nas rotas da lista, para esta máquina."""

    def __init__(self, app: Callable[..., Awaitable[None]]) -> None:
        self.app = app
        self.prefixo = get_settings().api_v1_prefix.rstrip("/")

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        cabecalhos = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        agent_id = claim_da_janela(cabecalhos.get("authorization"))
        if agent_id is None:
            await self.app(scope, receive, send)
            return
        caminho = str(scope.get("path") or "")
        caminho = caminho[len(self.prefixo):] if self.prefixo and caminho.startswith(self.prefixo) else caminho
        metodo = str(scope.get("method") or "GET").upper()
        if metodo in ("OPTIONS", "HEAD"):
            metodo = "GET"
        from infrastructure.database import get_session_factory

        # A mesma fábrica de sessões da API (nos testes, a do banco de teste).
        app = scope.get("app")
        fabrica = getattr(app, "dependency_overrides", {}).get(get_session_factory, get_session_factory)()

        def conferir() -> bool:
            with fabrica() as db:
                return permitido(db, agent_id, metodo, caminho)

        ok = await run_in_threadpool(conferir)
        if ok:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4403})
            return
        corpo = json.dumps({"detail": MENSAGEM, "code": "SESSAO_DA_JANELA"}).encode("utf-8")
        await send({"type": "http.response.start", "status": 403,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(corpo)).encode())]})
        await send({"type": "http.response.body", "body": corpo})
