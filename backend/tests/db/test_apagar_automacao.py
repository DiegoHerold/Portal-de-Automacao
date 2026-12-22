"""Apagar uma automação de vez (10/12/2026) no PostgreSQL: some de todas as telas (também das Arquivadas), a chave
fica livre, o que esperava na fila é cancelado, os disparos e as instâncias diretas são desligados, o histórico fica e,
com execução rodando, não apaga."""

from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import text

from modules.catalog.infrastructure.requisitos import cofre

from tests.db.semente import automacao, execucao, instancia_direta, maquina, publicar
from tests.db.test_fase7_campos import _admin


def test_apagar_some_de_tudo_cancela_a_fila_desliga_disparos_e_libera_a_chave(cliente, sessao) -> None:
    _admin(cliente, sessao)
    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    base = f"/api/v1/automations/{automation_id}"
    chave = f"dominio.integracao-{automation_id}"
    sessao.execute(text("UPDATE automations SET key = :k WHERE id = :a"), {"k": chave, "a": automation_id})
    sessao.commit()
    nome = sessao.execute(text("SELECT name FROM automations WHERE id = :a"), {"a": automation_id}).scalar_one()
    slug = cliente.get(base).json()["slug"]

    cliente.post(f"{base}/itens", json={"chave": "5081", "rotulo": "Matriz", "atributos": {}})
    pedido = cliente.post(f"{base}/itens/pedir-execucao", json={"chaves": ["5081"]})
    assert pedido.status_code == 201, pedido.text
    na_fila = pedido.json()["jobs"][0]["job_id"]
    _, ja_rodou = execucao(sessao, version_id, sessao.execute(text("SELECT now()")).scalar_one())
    sessao.execute(text("UPDATE task_executions SET status = 'succeeded' WHERE id = :j"), {"j": ja_rodou})
    sessao.commit()
    webhook = cliente.post("/api/v1/webhooks", json={"automation_id": automation_id, "nome": "ERP"})
    assert webhook.status_code == 201, webhook.text
    agendamento = cliente.post("/api/v1/schedules", json={"name": "todo dia", "automation_id": automation_id,
                                                          "schedule_type": "interval", "interval_seconds": 3600,
                                                          "timezone": "America/Sao_Paulo"})
    assert agendamento.status_code in (200, 201), agendamento.text
    instancia = instancia_direta(sessao, automation_id, maquina(sessao))
    codigo = cliente.post(f"{base}/instancias-diretas/codigos", json={})
    assert codigo.status_code in (200, 201), codigo.text
    # Os valores digitados para a automação (o cofre dela, também por máquina) e um segredo de reuso ligado a ela.
    cofre_ = cofre(sessao)
    ninguem = SimpleNamespace(id=None, organization_id=None)
    for chave_do_segredo in (f"ambiente.{chave}", f"ambiente.{chave}.maquina.m1", "gob-de-reuso"):
        criado = cofre_.criar(ninguem, {"chave": chave_do_segredo, "nome": chave_do_segredo,
                                        "campos": [{"nome": "senha", "oculto": True, "valor": "x"}]})
        cofre_.ligar(ninguem, criado["id"], automation_id)
    sessao.commit()

    apagada = cliente.post(f"{base}/apagar")
    assert apagada.status_code == 200, apagada.text
    assert apagada.json() == {"id": automation_id, "nome": nome, "canceladas_na_fila": 1, "agendamentos_arquivados": 1,
                              "webhooks_desligados": 1, "instancias_revogadas": 1, "valores_apagados": 2}
    restantes = sessao.execute(text("SELECT key FROM secrets WHERE key LIKE :a OR key = 'gob-de-reuso'"),
                               {"a": f"ambiente.{chave}%"}).scalars().all()
    assert restantes == ["gob-de-reuso"]

    # Some de todas as telas, também das Arquivadas, e não volta.
    assert automation_id not in [a["id"] for a in cliente.get("/api/v1/automations").json()]
    assert cliente.get(base).status_code == 404
    assert cliente.post(f"{base}/restaurar").status_code == 404
    assert cliente.post(f"{base}/apagar").status_code == 404
    assert cliente.delete(base).status_code == 404

    linha = sessao.execute(text("SELECT key, slug, status, is_active, apagada_em IS NOT NULL FROM automations WHERE id = :a"),
                           {"a": automation_id}).one()
    assert tuple(linha) == (f"{chave}~apagada-{automation_id}", f"{slug}~apagada-{automation_id}", "archived", False, True)

    # O que esperava foi cancelado (e a execução fechou); o que já rodou continua no histórico.
    tarefas = dict(sessao.execute(text("SELECT id, status FROM task_executions WHERE id IN (:a, :b)"),
                                  {"a": na_fila, "b": ja_rodou}).all())
    assert tarefas == {na_fila: "cancelled", ja_rodou: "succeeded"}
    assert sessao.execute(text("SELECT e.status FROM orchestration_executions e JOIN task_executions t"
                               " ON t.execution_id = e.id WHERE t.id = :j"), {"j": na_fila}).scalar_one() == "cancelled"

    # Disparos desligados, instância revogada com a sessão cortada, código sem valer.
    assert sessao.execute(text("SELECT ativo FROM webhooks WHERE automation_id = :a"), {"a": automation_id}).scalar_one() is False
    assert tuple(sessao.execute(text("SELECT status, is_active, archived_at IS NOT NULL FROM schedules WHERE automation_id = :a"),
                                {"a": automation_id}).one()) == ("archived", False, True)
    assert sessao.execute(text("SELECT status FROM direct_instances WHERE id = :i"), {"i": instancia}).scalar_one() == "revogada"
    assert sessao.execute(text("SELECT count(*) FROM direct_enrollment_codes WHERE automation_id = :a AND used_at IS NULL"
                               " AND expires_at > now()"), {"a": automation_id}).scalar_one() == 0

    # Auditado com o que era, e a chave serve para uma automação nova.
    auditoria = sessao.execute(text("SELECT before->>'key', after->>'canceladas_na_fila' FROM audit_events"
                                    " WHERE action = 'automation.deleted' AND resource_id = :a"), {"a": str(automation_id)}).all()
    assert [tuple(r) for r in auditoria] == [(chave, "1")]
    categoria = sessao.execute(text("SELECT category_id FROM automations WHERE id = :a"), {"a": automation_id}).scalar_one()
    nova = cliente.post("/api/v1/automations", json={"name": "De novo", "slug": slug, "key": chave, "category_id": categoria,
                                                     "executor_type": "agent"})
    assert nova.status_code == 201, nova.text
    assert nova.json()["id"] != automation_id and nova.json()["key"] == chave
    print(f"\napagar: {chave} -> {linha[0]}; fila 1 cancelada, histórico mantido, disparos e instância desligados;"
          " a chave voltou a servir para uma automação nova")


def test_apagar_com_execucao_rodando_nao_apaga(cliente, sessao) -> None:
    _admin(cliente, sessao)
    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    _, rodando = execucao(sessao, version_id, sessao.execute(text("SELECT now()")).scalar_one())

    recusada = cliente.post(f"/api/v1/automations/{automation_id}/apagar")
    assert recusada.status_code == 409 and "rodando" in recusada.text
    assert cliente.get(f"/api/v1/automations/{automation_id}").status_code == 200

    # Terminou: agora apaga (arquivada também apaga).
    sessao.execute(text("UPDATE task_executions SET status = 'failed' WHERE id = :j"), {"j": rodando})
    sessao.commit()
    assert cliente.delete(f"/api/v1/automations/{automation_id}").status_code == 204
    apagada = cliente.post(f"/api/v1/automations/{automation_id}/apagar")
    assert apagada.status_code == 200, apagada.text
    assert apagada.json()["canceladas_na_fila"] == 0
