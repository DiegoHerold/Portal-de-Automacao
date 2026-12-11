from workers.celery_app import celery_app
from infrastructure.database import SessionLocal
from modules.storage.dados.repositorio import backups_automaticos


@celery_app.task(name="workers.tasks.dados_tasks.backups_automaticos")
def backups() -> dict[str, object]:
    """ADR-071: os backups da política de cada conjunto de dados que venceram. O arquivo fica na máquina principal (ou
    na pasta autorizada); aqui só começa a operação."""
    with SessionLocal() as db:
        return {"iniciadas": backups_automaticos(db)}
