"""Testes com PostgreSQL de verdade (Fase 2 em diante).

Cria um banco descartável, aplica TODAS as migrations do zero e apaga no fim. Nunca usa
o banco do portal. Sem PostgreSQL acessível, os testes são pulados com o motivo.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

BACKEND = Path(__file__).resolve().parents[2]
NOME = "portal_testes_automaticos"
_BANCO_NO_LACO: list[str] = []


def _anotar_banco_no_laco(_conexao, _cursor, comando, *_resto) -> None:
    """Consulta feita na thread do laço do asyncio: enquanto ela espera, a API inteira para (ADR-087)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    pilha = [q for q in traceback.extract_stack() if str(BACKEND) in q.filename and "conftest" not in q.filename]
    if any(str(BACKEND / "tests") in q.filename for q in pilha):
        return  # o próprio teste assíncrono consultando, não a API
    quem = [f"{q.filename}:{q.lineno} {q.name}" for q in pilha]
    _BANCO_NO_LACO.append(f"{comando.strip()[:80]!r} em {quem[-3:]}")


@pytest.fixture(autouse=True)
def banco_fora_do_laco():
    """Reprova o teste em que uma rota ``async`` consultou o banco sem ``run_in_threadpool``/``asyncio.to_thread``."""
    _BANCO_NO_LACO.clear()
    yield
    assert not _BANCO_NO_LACO, "banco no laço da API:\n" + "\n".join(_BANCO_NO_LACO[:5])


@pytest.fixture(scope="session")
def engine():
    import psycopg

    from infrastructure.config import get_settings

    s = get_settings()
    try:
        admin = psycopg.connect(host=s.postgres_server, port=s.postgres_port, user=s.postgres_user,
                                password=s.postgres_password, dbname="postgres", autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL indisponível para os testes de banco: {exc}")
    admin.execute(f"DROP DATABASE IF EXISTS {NOME} WITH (FORCE)")
    admin.execute(f"CREATE DATABASE {NOME}")
    migracao = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND,
                              env={**os.environ, "POSTGRES_DB": NOME}, capture_output=True, text=True)
    if migracao.returncode != 0:
        pytest.fail(f"migrations falharam:\n{migracao.stderr[-3000:]}")
    motor = create_engine(f"{s.database_url.rsplit('/', 1)[0]}/{NOME}")
    event.listen(motor, "before_cursor_execute", _anotar_banco_no_laco)
    # O banco de teste é um só para a suíte e acumula tentativas "rodando" de testes anteriores:
    # o limite de execuções ao mesmo tempo (padrão 20) travaria a fila. Teste do limite: test_limites_e_limpeza.
    with motor.begin() as conexao:
        conexao.exec_driver_sql("UPDATE system_limits SET value = 500 "
                                "WHERE key = 'execution.max_concurrent' AND organization_id IS NULL")
    from modules.telemetry.infrastructure.realtime.postgres import usar_motor

    usar_motor(motor)  # avisos e escuta (LISTEN/NOTIFY) no banco de teste, nunca no real
    yield motor
    usar_motor(None)
    motor.dispose()
    admin.execute(f"DROP DATABASE IF EXISTS {NOME} WITH (FORCE)")
    admin.close()


@pytest.fixture(scope="session", autouse=True)
def raiz_de_teste(tmp_path_factory):
    """A raiz de confiança DE TESTE no lugar de ``contracts/release/v1/raiz/raiz.pem`` (que não existe e
    que nenhum teste cria): ``confianca.CAMINHO_RAIZ`` aponta para um arquivo temporário com a raiz de
    ``tests/db/confianca_de_teste.py``; ``PORTAL_TESTES_RAIZ`` leva o mesmo ao Portal de verdade."""
    from modules.shared.infrastructure import confianca
    from tests.db.confianca_de_teste import RAIZ_PEM

    from infrastructure.config import get_settings

    arquivo = tmp_path_factory.mktemp("raiz_de_teste") / "raiz.pem"
    arquivo.write_text(RAIZ_PEM, encoding="ascii")
    # As versões do Portal Biason (Fase 4) de uma pasta vazia da suíte, nunca as de agent/versoes do repositório
    # (assinadas pela chave de verdade, que a raiz de teste não reconhece).
    versoes = tmp_path_factory.mktemp("versoes_do_agent")
    runtimes = tmp_path_factory.mktemp("runtimes")  # idem para o Python das automações (Fase 5)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(confianca, "CAMINHO_RAIZ", arquivo)
        mp.setenv("PORTAL_TESTES_RAIZ", str(arquivo))
        mp.setenv("AGENT_VERSOES_DIR", str(versoes))
        mp.setenv("AGENT_RUNTIMES_DIR", str(runtimes))
        get_settings.cache_clear()
        yield arquivo
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def portal_real(engine, tmp_path_factory, raiz_de_teste):
    """Portal de verdade (uvicorn em HTTPS com CA de teste) num subprocesso, no banco de teste. Um só
    para a sessão (``tests/db/portal_real.py``); encerrado no fim, mesmo se um teste falhar."""
    from tests.db.portal_real import subir_portal

    with subir_portal(tmp_path_factory.mktemp("portal_real")) as portal:
        yield portal


@pytest.fixture
def sessao(engine) -> Session:
    fabrica = sessionmaker(bind=engine, expire_on_commit=False)
    db = fabrica()
    yield db
    db.rollback()
    db.close()


@pytest.fixture
def cliente(engine, monkeypatch):
    """API real com o banco de teste. O usuário é um administrador (permissões em teste próprio)."""
    from fastapi.testclient import TestClient

    import bootstrap.api as bootstrap_api
    from bootstrap.api import create_api_application
    from infrastructure.database import get_db, get_session_factory
    from modules.access.api.dependencies import get_current_user

    app = create_api_application()
    fabrica = sessionmaker(bind=engine, expire_on_commit=False)
    # A inicialização (papéis, categorias e admin padrão) roda no banco de teste, nunca no real.
    monkeypatch.setattr(bootstrap_api, "SessionLocal", fabrica)

    def _db():
        db = fabrica()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _db
    # Streams e esperas longas abrem sessões curtas pela fábrica: também no banco de teste.
    app.dependency_overrides[get_session_factory] = lambda: fabrica
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, role=SimpleNamespace(slug="admin"))
    with TestClient(app) as c:
        yield c
