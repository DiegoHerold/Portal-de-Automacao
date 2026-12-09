from workers.celery_app import celery_app
from infrastructure.database import SessionLocal
from modules.fleet.infrastructure.distribuicoes import admitir_na_fila
from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado


@celery_app.task(name="workers.tasks.versoes_do_agent_tasks.distribuir")
def distribuir() -> dict[str, object]:
    """Fase 4: versão nova no projeto entra no piloto, o que passou 24 h no piloto é promovido e cada máquina recebe o
    estado desejado novo (se mudou). A tela e a conexão do Agent fazem o mesmo na hora; isto pega o que muda sozinho
    (``git pull`` com versão nova, as 24 h). Fase 3: a fila da distribuição anda (o que a conexão e o andamento não
    pegaram)."""
    with SessionLocal() as db:
        estado = montar_estado_desejado(db)
        promovidas = estado.versoes.promover_vencidas()
        novas = estado.atualizar()
        db.commit()
        avisar(estado.agents_avisar)
        admitidas = admitir_na_fila(db)
    return {"promovidas": promovidas, "revisoes_novas": novas, "distribuicao_admitidas": admitidas}
