from celery import Celery
from celery.signals import after_setup_logger

from infrastructure.config import get_settings
from infrastructure.logging import sem_enderecos_no_log

settings = get_settings()

# Worker e beat: o endereço dos pedidos do httpx (que pode levar token) nunca vai para o log.
sem_enderecos_no_log()


@after_setup_logger.connect
def _sem_enderecos_no_log(**_: object) -> None:
    sem_enderecos_no_log()


celery_app = Celery(
    "portal_automacoes",
    broker=settings.redis_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.task_default_queue = "normal"
celery_app.conf.task_routes = {
    "workers.tasks.dispatch_tasks.schedule_ready_tasks": {"queue": "normal"},
    "workers.tasks.schedule_tasks.sync": {"queue": "normal"},
}

# Import so Celery Beat (and the worker's task registry) knows about it --
# Beat only schedules tasks that have already been imported/registered.
from workers.tasks import schedule_tasks  # noqa: E402,F401
from workers.tasks import housekeeping_tasks  # noqa: E402,F401
from workers.tasks import fluxos_tasks  # noqa: E402,F401
from workers.tasks import dispatch_tasks  # noqa: E402,F401
from workers.tasks import notificacoes_tasks  # noqa: E402,F401
from workers.tasks import correio_tasks  # noqa: E402,F401
from workers.tasks import pendencias_tasks  # noqa: E402,F401
from workers.tasks import versoes_do_agent_tasks  # noqa: E402,F401
from workers.tasks import dados_tasks  # noqa: E402,F401

celery_app.conf.beat_schedule = {
    "sync-schedules-every-minute": {
        "task": "workers.tasks.schedule_tasks.sync",
        "schedule": 60.0,
    },
    # Fluxos em blocos: uma fatia por execução pronta (rodando ou com a espera vencida)
    "avancar-fluxos-every-2-seconds": {
        "task": "workers.tasks.fluxos_tasks.avancar",
        "schedule": 2.0,
    },
    "detect-stale-agents-every-minute": {
        "task": "workers.tasks.housekeeping_tasks.detect_stale_agents",
        "schedule": 60.0,
    },
    "expire-execution-offers-every-30-seconds": {
        "task": "workers.tasks.housekeeping_tasks.expire_execution_offers",
        "schedule": 30.0,
    },
    "dispatch-queue-every-5-seconds": {
        "task": "workers.tasks.dispatch_tasks.dispatch_queue",
        "schedule": 5.0,
        # Cada volta escuta os avisos até a seguinte (ADR-089): uma volta atrasada não vale mais a pena rodar.
        "options": {"expires": 5.0},
    },
    "schedule-ready-tasks-every-5-seconds": {
        "task": "workers.tasks.dispatch_tasks.schedule_ready_tasks",
        "schedule": 5.0,
    },
    "reconcile-expired-leases-every-15-seconds": {
        "task": "workers.tasks.housekeeping_tasks.reconcile_expired_leases",
        "schedule": 15.0,
    },
    "detect-lost-attempts-every-20-seconds": {
        "task": "workers.tasks.housekeeping_tasks.detect_lost_attempts",
        "schedule": 20.0,
    },
    "force-cancel-executions-every-30-seconds": {
        "task": "workers.tasks.housekeeping_tasks.force_cancel_execution_attempts",
        "schedule": 30.0,
    },
    # Fase 6: notificações (detectar a cada 30 s; e-mail só sai se o envio estiver ligado)
    "detectar-notificacoes-every-30-seconds": {
        "task": "workers.tasks.notificacoes_tasks.detectar",
        "schedule": 30.0,
    },
    "enviar-notificacoes-every-60-seconds": {
        "task": "workers.tasks.notificacoes_tasks.enviar",
        "schedule": 60.0,
    },
    # ADR-094: a execução que espera uma pessoa e passou do prazo (mais 1 min de folga) é parada com o motivo
    "parar-esperas-vencidas-every-30-seconds": {
        "task": "workers.tasks.notificacoes_tasks.parar_esperas_vencidas",
        "schedule": 30.0,
    },
    # Retenção por automação: sem prazo definido não apaga nada
    "aplicar-retencao-every-hour": {
        "task": "workers.tasks.notificacoes_tasks.aplicar_retencao",
        "schedule": 3600.0,
    },
    # Limpeza do sistema (notificações, medições, sessões vencidas...): regras em
    # modules/governance/domain/configuracoes.py, prazos em Governança > Retenção
    # E-mail centralizado (13/11/2026): reenvio do que ficou na fila por falha temporária
    # Pendências (13/11/2026): item em atenção vira pendência; sem aviso da automação, e-mail para quem pediu
    "avisar-pendencias-every-30-seconds": {
        "task": "workers.tasks.pendencias_tasks.avisar",
        "schedule": 30.0,
    },
    "reenviar-emails-every-15-seconds": {
        "task": "workers.tasks.correio_tasks.enviar_pendentes",
        "schedule": 15.0,
    },
    # Fase 4 do Agent: versões do Portal Biason pelos anéis (piloto, promoção em 24 h, estado desejado)
    # Dados das automações (ADR-071): backups automáticos que venceram (o arquivo fica na máquina, nunca no Portal)
    # A preparação dos dados escolhida (dump a importar) começa assim que nada a segura, sem esperar a máquina avisar
    "retomar-preparacoes-dos-dados-every-30-seconds": {
        "task": "workers.tasks.dados_tasks.retomar_preparacoes",
        "schedule": 30.0,
    },
    "backups-dos-dados-every-5-minutes": {
        "task": "workers.tasks.dados_tasks.backups_automaticos",
        "schedule": 300.0,
    },
    "distribuir-versoes-do-agent-every-5-minutes": {
        "task": "workers.tasks.versoes_do_agent_tasks.distribuir",
        "schedule": 300.0,
    },
    "aplicar-limpeza-do-sistema-every-30-minutes": {
        "task": "workers.tasks.housekeeping_tasks.aplicar_limpeza_do_sistema",
        "schedule": 1800.0,
    },
}
celery_app.conf.timezone = "UTC"
