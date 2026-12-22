import logging
import time

from workers.celery_app import celery_app
from infrastructure.database import SessionLocal
from modules.dispatch.application.use_cases import ScheduleReadyTasks, ScheduleTaskExecution
from modules.dispatch.infrastructure.adapters import build_dispatch_adapters

logger = logging.getLogger(__name__)

# O despacho fica de ouvido aberto entre uma volta do beat e a seguinte (ADR-089): job novo, máquina livre ou Agent
# conectado viram uma rodada na hora, e não na próxima volta de 5 s.
JANELA_DE_ESCUTA_S = 4.5
# Uma escuta por vez no Portal todo (as outras voltas, se cruzarem, só fazem uma rodada).
TRAVA_DA_ESCUTA = 870_312_086


def _scheduler(adapters) -> ScheduleTaskExecution:
    return ScheduleTaskExecution(
        adapters.ready_tasks,
        adapters.attempts,
        adapters.offers,
        adapters.automation_versions,
        adapters.candidates,
        adapters.decisions,
        adapters.reservations,
        adapters.locks,
        adapters.commands,
        adapters.outbox,
        adapters.transaction,
    )


@celery_app.task(name="workers.tasks.dispatch_tasks.schedule_ready_tasks")
def schedule_ready_tasks(limit: int = 20) -> dict:
    with SessionLocal() as db:
        adapters = build_dispatch_adapters(db)
        result = ScheduleReadyTasks(adapters.ready_tasks, _scheduler(adapters), adapters.transaction).execute(limit=limit)
        return {
            "scheduler_run_id": result.scheduler_run_id,
            "scanned": result.scanned,
            "scheduled": result.scheduled,
            "skipped": result.skipped,
        }


def rodada_do_despacho(fabrica=SessionLocal) -> dict:
    """Uma rodada: marca perdidos, entrega à máquina livre e, ao Agent, já faz a oferta (sem esperar o
    ``schedule_ready_tasks``, que continua de reserva)."""
    from modules.dispatch.api.fila import despachar_agora

    with fabrica() as db:
        resultado = despachar_agora(db)
        ao_agent = [e["job_id"] for e in resultado["entregues"] if e.get("modo") == "agente"]
        if ao_agent:
            scheduler = _scheduler(build_dispatch_adapters(db))
            for job_id in ao_agent:
                try:
                    scheduler.execute(job_id)
                except Exception:  # noqa: BLE001 - a reserva do schedule_ready_tasks tenta de novo
                    db.rollback()
                    logger.exception("a oferta imediata do job %s falhou; fica para a próxima volta", job_id)
        return {"perdidos": resultado["perdidos"], "entregues": len(resultado["entregues"]),
                "encerrados": len(resultado.get("encerrados") or [])}


def _avisar_pessoas() -> None:
    """Uma automação passou a esperar uma pessoa (ADR-094): detecta e envia as notificações já, fora desta escuta."""
    from workers.tasks.notificacoes_tasks import avisar_agora

    avisar_agora.delay()


def _escutar(janela_s: float, fabrica=SessionLocal, motor=None, ao_avisar_pessoas=_avisar_pessoas) -> int:
    """Escuta o aviso do despacho por ``janela_s`` e roda uma rodada a cada aviso. Devolve quantas rodadas fez. Na
    mesma escuta, o aviso de uma espera por pessoa (ADR-094) põe as notificações para sair na hora."""
    import psycopg

    from modules.shared.infrastructure.avisos import CANAL_DESPACHO, CANAL_NOTIFICACOES
    from infrastructure.database import engine

    url = (motor or engine).url
    rodadas = 0
    with psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password, dbname=url.database,
                         autocommit=True, connect_timeout=5) as conexao:
        if not conexao.execute("SELECT pg_try_advisory_lock(%s)", (TRAVA_DA_ESCUTA,)).fetchone()[0]:
            return 0
        conexao.execute(f"LISTEN {CANAL_DESPACHO}")
        conexao.execute(f"LISTEN {CANAL_NOTIFICACOES}")
        fim = time.monotonic() + janela_s
        while (resta := fim - time.monotonic()) > 0:
            avisos = list(conexao.notifies(timeout=resta, stop_after=1))
            if not avisos:
                break
            time.sleep(0.05)  # junta os avisos de uma mesma ação numa rodada só
            canais = {a.channel for a in avisos} | {a.channel for a in conexao.notifies(timeout=0)}
            if CANAL_NOTIFICACOES in canais:
                try:
                    ao_avisar_pessoas()
                except Exception:  # noqa: BLE001 - a volta de 30 s das notificações avisa do mesmo jeito
                    logger.warning("o aviso imediato da espera por pessoa falhou", exc_info=True)
            if CANAL_DESPACHO in canais:
                rodada_do_despacho(fabrica)
                rodadas += 1
    return rodadas


@celery_app.task(name="workers.tasks.dispatch_tasks.dispatch_queue")
def dispatch_queue() -> dict:
    """Ciclo da fila (Fase 3): marca jobs perdidos do modo direto e entrega os jobs às máquinas livres, na ordem da
    fila; depois, até a próxima volta, roda de novo a cada aviso (ADR-089)."""
    resultado = rodada_do_despacho()
    try:
        resultado["rodadas_por_aviso"] = _escutar(JANELA_DE_ESCUTA_S)
    except Exception:  # noqa: BLE001 - sem a escuta, o despacho segue a cada 5 s
        logger.warning("a escuta do despacho falhou; segue no ritmo do beat", exc_info=True)
    return resultado
