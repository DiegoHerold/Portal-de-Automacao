"""Portal de verdade num subprocesso, para os testes de ponta a ponta do Agent (Fase 1, Pacote E).

``uvicorn`` como o ``scripts/portal.ps1`` sobe (``--ws-max-size 1048576``), em HTTPS com uma
CA de teste (``sdk/python/simuladores/certificados.py``), numa porta livre de 127.0.0.1, no banco
descartável dos testes (``POSTGRES_DB``), com a saída estrita do gateway e a pasta temporária de
arquivos da suíte (a mesma do processo dos testes: o pacote gravado aqui é servido lá). O processo
é encerrado no fim, mesmo se o teste falhar. A saída do uvicorn vai para um arquivo (``log``) que o
teste mostra quando o Portal não sobe. O app é ``tests.db.app_de_teste:app``: o mesmo ``main:app``, com a
raiz de confiança de teste (``PORTAL_TESTES_RAIZ``) no lugar de ``raiz.pem``, que não existe; o Agent
simulado recebe a mesma raiz (``agent()``).

Também os apoios comuns dos dois arquivos de teste: IP de origem por máquina (o cadastro aceita 5
pedidos novos por IP por hora), login real de um usuário com o papel pedido e aprovação do cadastro.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import httpx
from sqlalchemy import text

from tests.db.conftest import NOME
from tools.agent_simulado import AgentSimulado, contexto_tls

BACKEND = Path(__file__).resolve().parents[2]
SDK = BACKEND.parent / "sdk" / "python"
if str(SDK) not in sys.path:
    sys.path.insert(0, str(SDK))

from simuladores import certificados  # noqa: E402

SENHA = "Senha-de-teste-1"


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _final_do_log(caminho: Path) -> str:
    try:
        return caminho.read_text(encoding="utf-8", errors="replace")[-4000:]
    except OSError:
        return "(sem log)"


@contextlib.contextmanager
def subir_portal(pasta: Path) -> Iterator[SimpleNamespace]:
    """Sobe o Portal e devolve ``url``, ``ca`` (arquivo da CA de teste), ``log`` e ``processo``."""
    ca, cert, chave = certificados.gerar(pasta / "tls", "localhost")
    porta = _porta_livre()
    url = f"https://127.0.0.1:{porta}"
    log = pasta / "uvicorn.log"
    ambiente = {
        **os.environ,
        "POSTGRES_DB": NOME,
        "LOCAL_STORAGE_PATH": os.environ["LOCAL_STORAGE_PATH"],  # temporária (backend/conftest.py)
        "STORAGE_BACKEND": "local",
        "PORTAL_GATEWAY_SAIDA_ESTRITA": "1",
        "BACKEND_PUBLIC_URL": url,
        "PYTHONIOENCODING": "utf-8",
    }
    comando = [sys.executable, "-m", "uvicorn", "tests.db.app_de_teste:app", "--host", "127.0.0.1", "--port", str(porta),
               "--ws-max-size", "1048576", "--forwarded-allow-ips", "127.0.0.1",
               "--ssl-certfile", str(cert), "--ssl-keyfile", str(chave)]
    with open(log, "wb") as saida:
        portal = SimpleNamespace(url=url, ca=str(ca), log=log, processo=None)

        def iniciar() -> None:
            if portal.processo is not None and portal.processo.poll() is None:
                raise RuntimeError("O Portal de teste já está em execução.")
            portal.processo = subprocess.Popen(comando, cwd=BACKEND, env=ambiente, stdout=saida, stderr=subprocess.STDOUT)
            tls = contexto_tls(ca)
            limite = time.monotonic() + 60
            while True:
                try:
                    with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2, context=tls):
                        return
                except OSError:
                    if portal.processo.poll() is not None:
                        raise RuntimeError(f"o Portal não subiu:\n{_final_do_log(log)}") from None
                    if time.monotonic() > limite:
                        raise RuntimeError(f"o Portal não respondeu em 60 s:\n{_final_do_log(log)}") from None
                    time.sleep(0.3)

        try:
            iniciar()
            portal.reiniciar = iniciar
            yield portal
        finally:
            if portal.processo is not None and portal.processo.poll() is None:
                portal.processo.terminate()
                try:
                    portal.processo.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    portal.processo.kill()
                    portal.processo.wait(timeout=10)


def ip_de_maquina() -> str:
    """Um IP de origem novo (vai no ``X-Forwarded-For``, como o nginx manda)."""
    n = uuid.uuid4().int
    return f"10.{n % 250 + 1}.{(n >> 8) % 250 + 1}.{(n >> 16) % 250 + 1}"


def agent(portal: SimpleNamespace, **kwargs: Any) -> AgentSimulado:
    from tests.db.confianca_de_teste import RAIZ_PEM

    return AgentSimulado(portal.url, portal.ca, ip_de_origem=ip_de_maquina(), **{"raiz": RAIZ_PEM, **kwargs})


def entrar(portal: SimpleNamespace, sessao: Any, funcionalidades: str) -> httpx.Client:
    """Usuário novo com um papel só com ``funcionalidades`` (JSON, ex. ``{"maquinas": "gerenciar"}``),
    logado de verdade no Portal (``POST /auth/login`` por HTTPS). Devolve o cliente com o token."""
    from modules.access.infrastructure.hashing.passwords import PasslibPasswordHasher

    sufixo = uuid.uuid4().hex[:8]
    papel = sessao.execute(text("INSERT INTO roles (name, slug, description, status, is_system, funcionalidades)"
                                " VALUES (:n, :s, 'teste de ponta a ponta', 'active', false, CAST(:f AS jsonb)) RETURNING id"),
                           {"n": f"Papel {sufixo}", "s": f"papel-{sufixo}", "f": funcionalidades}).scalar_one()
    email = f"{sufixo}@teste.invalid"
    sessao.execute(text("INSERT INTO users (name, email, password_hash, role_id, status, is_active)"
                        " VALUES (:n, :e, :h, :r, 'active', true)"),
                   {"n": f"Pessoa {sufixo}", "e": email, "h": PasslibPasswordHasher().hash(SENHA), "r": papel})
    sessao.commit()
    cliente = httpx.Client(base_url=portal.url, verify=contexto_tls(portal.ca), timeout=15)
    resposta = cliente.post("/api/v1/auth/login", json={"email": email, "password": SENHA})
    assert resposta.status_code == 200 and "access_token" in resposta.json(), resposta.text
    cliente.headers["Authorization"] = f"Bearer {resposta.json()['access_token']}"
    return cliente


def aprovar(administrador: Any, ag: AgentSimulado, **corpo: Any) -> Any:
    """``POST /agents/cadastros/{id}/aprovar`` com o código que a máquina mostra, criando uma máquina
    dedicada com o nome dela. ``administrador``: cliente HTTPS logado ou o ``cliente`` em processo."""
    dados = {"codigo_conferencia": ag.codigo, "nova_maquina": {"nome": ag.nome_maquina}, "tipo": "dedicada", **corpo}
    return administrador.post(f"/api/v1/agents/cadastros/{ag.pedido['enrollment_id']}/aprovar", json=dados)


def agent_conectado(portal: SimpleNamespace, administrador: Any, **kwargs: Any) -> AgentSimulado:
    """Agent cadastrado, aprovado numa máquina dedicada nova, conectado e com um heartbeat (sessão de
    tela livre): pronto para receber jobs."""
    ag = agent(portal, **kwargs)
    ag.cadastrar()
    aprovado = aprovar(administrador, ag)
    assert aprovado.status_code == 200, aprovado.text
    ag.aguardar_aprovacao()
    ag.conectar()
    ag.heartbeat()
    return ag
