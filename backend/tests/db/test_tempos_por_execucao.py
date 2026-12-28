"""Quanto tempo leva a execução inteira (22/12/2026, ADR-092) no PostgreSQL: o tempo exato de cada execução, quantos
itens, em quantas janelas e as pausas; a estimativa por item; e a Agenda usando a mesma estimativa."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from tests.db.semente import agente, automacao, execucao, maquina, novo, publicar, tentativa_agente
from tests.db.test_fase7_campos import _admin

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def _terminar(sessao, execution_id: str, job_id: str, automation_id: int, inicio: datetime, segundos: float,
              itens: list[tuple[str, float, float, str]]) -> None:
    """Itens: (chave, começou aos s, terminou aos s, situação)."""
    sessao.execute(text("UPDATE orchestration_executions SET status = 'succeeded', started_at = :i, completed_at = :f"
                        " WHERE id = :e"), {"i": inicio, "f": inicio + timedelta(seconds=segundos), "e": execution_id})
    for chave, de, ate, situacao in itens:
        sessao.execute(text("INSERT INTO execution_items (id, execution_id, task_execution_id, automation_id, item_key,"
                            " configuration, work_signature, status, started_at, completed_at, updated_at)"
                            " VALUES (:id, :e, :t, :a, :k, '{}', '', :s, :de, :ate, now())"),
                       {"id": novo("itm"), "e": execution_id, "t": job_id, "a": automation_id, "k": chave, "s": situacao,
                        "de": inicio + timedelta(seconds=de), "ate": inicio + timedelta(seconds=ate)})
    sessao.commit()


def test_tempo_exato_de_cada_execucao_e_a_estimativa_na_agenda(cliente, sessao) -> None:
    _admin(cliente, sessao)
    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    # 6 empresas em 3 janelas, 2 minutos (uma com erro): 60 s por empresa numa janela.
    e1, j1 = execucao(sessao, version_id, T0)
    _terminar(sessao, e1, j1, automation_id, T0, 120,
              [(f"c{i}", 0 if i < 3 else 60, 60 if i < 3 else 120, "erro" if i == 5 else "ok") for i in range(6)])
    # Depois, 2 empresas numa janela em 200 s, dos quais 80 s esperando uma pessoa (CAPTCHA).
    t1 = T0 + timedelta(days=1)
    e2, j2 = execucao(sessao, version_id, t1)
    _terminar(sessao, e2, j2, automation_id, t1, 200, [("c0", 0, 100, "ok"), ("c1", 100, 200, "ok")])
    tentativa = tentativa_agente(sessao, j2, agente(sessao, maquina(sessao)))
    sessao.execute(text("INSERT INTO attempt_pauses (execution_attempt_id, start_sequence, reason, started_at, ended_at)"
                        " VALUES (:a, 1, 'espera', :i, :f)"),
                   {"a": tentativa, "i": t1 + timedelta(seconds=10), "f": t1 + timedelta(seconds=90)})
    sessao.commit()

    tempos = cliente.get(f"/api/v1/automations/{automation_id}/tempos/geral")
    assert tempos.status_code == 200, tempos.text
    corpo = tempos.json()
    recente, antiga = corpo["execucoes"]
    assert (recente["execucao_id"], recente["duracao_s"], recente["pausado_s"], recente["liquida_s"],
            recente["itens"], recente["janelas"], recente["por_item_s"]) == (e2, 200, 80, 120, 2, 1, 60)
    assert (antiga["itens"], antiga["itens_ok"], antiga["itens_erro"], antiga["janelas"], antiga["por_item_s"]) == (6, 5, 1, 3, 60)
    # A próxima: a mediana das empresas (6 e 2: 4) com as janelas da mais recente (1): 4 x 60 s.
    # ADR-098: aprendida do tempo de cada empresa (60 s; a do CAPTCHA, 100 s menos os 80 s esperando = 20 s), sem
    # preparação nem encerramento neste exemplo.
    e = corpo["estimativa"]
    assert {k: e[k] for k in ("segundos", "por_item_s", "itens", "janelas", "amostras", "base", "texto", "antes_s",
                              "depois_s", "origem_dos_itens")} == {
        "segundos": 240, "por_item_s": 60, "itens": 4, "janelas": 1, "amostras": 2, "base": "aprendida",
        "texto": "aprendido das últimas 2 execuções que deram certo", "antes_s": 0, "depois_s": 0,
        "origem_dos_itens": "mediana"}
    assert (recente["antes_s"], recente["itens_s"], recente["depois_s"]) == (0, 120, 0)
    # Simulando 40 empresas em 3 janelas.
    assert cliente.get(f"/api/v1/automations/{automation_id}/tempos/geral?itens=40&janelas=3").json()["estimativa"]["segundos"] == 800

    # A Agenda usa a mesma estimativa, e ela acompanha cada execução que termina.
    dia = date.today() + timedelta(days=2)
    criado = cliente.post("/api/v1/schedules", json={"automation_id": automation_id, "recurrence_type": "once",
                                                     "specific_date": dia.isoformat(), "time_of_day": "08:00"})
    assert criado.status_code in (200, 201), criado.text
    de, ate = (dia - timedelta(days=1)).isoformat(), (dia + timedelta(days=1)).isoformat()

    def estimado() -> float | None:
        agenda = cliente.get(f"/api/v1/schedules/calendar?from={de}&to={ate}")
        assert agenda.status_code == 200, agenda.text
        (item,) = [i for i in agenda.json()["items"] if i["schedule_id"] == criado.json()["id"]]
        return item["estimated_duration_seconds"]

    assert estimado() == 240
    t2 = T0 + timedelta(days=2)
    e3, j3 = execucao(sessao, version_id, t2)
    # Agora 10 empresas numa janela, 60 s cada: a mediana das empresas (6, 2, 10) vira 6, e a agenda acompanha.
    _terminar(sessao, e3, j3, automation_id, t2, 600, [(f"c{i}", 60 * i, 60 * (i + 1), "ok") for i in range(10)])
    assert estimado() == 360
