"""Pôr na fila e começar na máquina sem esperar as voltas fixas (ADR-089): os avisos saem no commit e acordam a
entrega de comandos ao Agent e o despacho, que já faz a oferta."""

from __future__ import annotations

import threading
import time

import psycopg
from sqlalchemy import text

from tests.db.test_maquinas_do_despacho import _cenario, _gravar, _pedir, _so_as_maquinas_do_cenario  # noqa: F401


def _escuta(engine, canal: str) -> psycopg.Connection:
    url = engine.url
    conexao = psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password,
                              dbname=url.database, autocommit=True)
    conexao.execute(f"LISTEN {canal}")
    return conexao


def test_comando_novo_avisa_a_conexao_do_agent_so_no_commit(sessao, engine) -> None:
    from modules.fleet.infrastructure.repositories.sqlalchemy_fleet import SqlAlchemyAgentCommandRepository
    from modules.shared.infrastructure.avisos import CANAL_COMANDOS

    _, _, m = _cenario(sessao)
    conexao = _escuta(engine, CANAL_COMANDOS)
    try:
        SqlAlchemyAgentCommandRepository(sessao).create(m["agente_A"], "agent.diagnostic.request", {"scope": "basic"})
        assert list(conexao.notifies(timeout=0.5, stop_after=1)) == []
        sessao.commit()
        avisos = list(conexao.notifies(timeout=3, stop_after=1))
        assert [a.payload for a in avisos] == [m["agente_A"]]
    finally:
        conexao.close()


def test_despacho_acorda_com_o_job_novo_e_ja_faz_a_oferta(sessao, cliente, engine) -> None:
    from sqlalchemy.orm import sessionmaker

    from workers.tasks.dispatch_tasks import _escutar

    automation_id, version_id, m = _cenario(sessao)
    _gravar(cliente, automation_id, [m["A"]])
    fabrica = sessionmaker(bind=engine, expire_on_commit=False)
    rodadas: list[int] = []
    escuta = threading.Thread(target=lambda: rodadas.append(_escutar(6.0, fabrica, engine)))
    escuta.start()
    time.sleep(0.5)
    inicio = time.monotonic()
    job = _pedir(cliente, version_id, "8601")
    situacao = None
    while time.monotonic() - inicio < 5.0:
        sessao.expire_all()
        situacao = sessao.execute(text(
            "SELECT status, last_scheduling_attempt_at IS NOT NULL OR EXISTS (SELECT 1 FROM execution_attempts a"
            " WHERE a.task_execution_id = t.id) AS ofertou FROM task_executions t WHERE id = :t"), {"t": job}).one()
        if situacao.ofertou:
            break
        time.sleep(0.1)
    levou = time.monotonic() - inicio
    escuta.join()
    assert situacao is not None and situacao.ofertou, situacao
    # Sem o aviso, nada acontece nesta janela (a volta de reserva do beat não roda no teste); com carga, leva uns 3 s.
    assert levou < 4.0, f"levou {levou:.1f}s"
    assert rodadas and rodadas[0] >= 1


def test_escuta_e_uma_so_no_portal_todo(engine) -> None:
    from sqlalchemy.orm import sessionmaker

    from workers.tasks.dispatch_tasks import TRAVA_DA_ESCUTA, _escutar

    url = engine.url
    with psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password, dbname=url.database,
                         autocommit=True) as outra:
        assert outra.execute("SELECT pg_try_advisory_lock(%s)", (TRAVA_DA_ESCUTA,)).fetchone()[0]
        inicio = time.monotonic()
        assert _escutar(3.0, sessionmaker(bind=engine), engine) == 0
        assert time.monotonic() - inicio < 1.0


def test_espera_por_pessoa_poe_as_notificacoes_para_sair_na_hora_sem_rodada_do_despacho(engine) -> None:
    """ADR-094: a pausa ``pessoa`` avisa no commit, e a mesma escuta do despacho chama as notificações (sem rodar a fila)."""
    from sqlalchemy.orm import sessionmaker

    from modules.shared.infrastructure.avisos import CANAL_NOTIFICACOES
    from workers.tasks.dispatch_tasks import _escutar

    chamadas: list[float] = []
    rodadas: list[int] = []
    escuta = threading.Thread(target=lambda: rodadas.append(
        _escutar(3.0, sessionmaker(bind=engine), engine, ao_avisar_pessoas=lambda: chamadas.append(time.monotonic()))))
    escuta.start()
    time.sleep(0.5)
    url = engine.url
    with psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password, dbname=url.database,
                         autocommit=True) as outra:
        inicio = time.monotonic()
        outra.execute("SELECT pg_notify(%s, %s)", (CANAL_NOTIFICACOES, "att_x"))
    escuta.join(10)
    assert len(chamadas) == 1 and chamadas[0] - inicio < 1.0
    assert rodadas == [0], "aviso de notificação não roda o despacho"
