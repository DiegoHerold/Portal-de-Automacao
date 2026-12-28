"""Histórico: o resumo do período e o filtro "últimos N dias", só com o que a pessoa vê."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from tests.db.semente import automacao, maquina
from tests.db.test_fase4_acompanhar import como
from tests.db.test_fase6_notificacoes_retencao import _conceder, _usuario
from tests.db.test_painel_rapido import _rodou


def test_resumo_e_periodo(cliente, sessao) -> None:
    a1, v1 = automacao(sessao)
    a2, v2 = automacao(sessao)
    m = maquina(sessao, f"HIST-{uuid.uuid4().hex[:4]}")
    agora = datetime.now(UTC)
    _rodou(sessao, v1, m, a1, agora - timedelta(minutes=50), [])
    _rodou(sessao, v1, m, a1, agora - timedelta(days=3), [])
    falha = _rodou(sessao, v1, m, a1, agora - timedelta(minutes=20), [])
    sessao.execute(text("UPDATE orchestration_executions SET status = 'failed', started_at = :i WHERE id = :e"),
                   {"i": agora - timedelta(minutes=30), "e": falha})
    _rodou(sessao, v2, m, a2, agora - timedelta(minutes=10), [])
    sessao.execute(text("UPDATE orchestration_executions SET started_at = completed_at - interval '10 minutes'"
                        " WHERE status = 'succeeded' AND started_at IS NULL"))
    sessao.commit()

    hoje = cliente.get("/api/v1/historico/resumo", params={"dias": 2, "automacao": a1}).json()  # 2: não depende da hora do teste
    assert (hoje["total"], hoje["concluidas"], hoje["com_falha"]) == (2, 1, 1)
    assert hoje["duracao_media_s"] == 600  # só as que deram certo entram na média
    semana = cliente.get("/api/v1/historico/resumo", params={"dias": 7, "automacao": a1}).json()
    assert (semana["total"], semana["concluidas"]) == (3, 2)
    so_hoje = cliente.get("/api/v1/historico", params={"dias": 2, "automacao": a1}).json()["execucoes"]
    assert len(so_hoje) == 2

    pessoa, _ = _usuario(sessao, "sem_permissao")
    _conceder(sessao, a2, pessoa, ["ver_execucoes"])
    with como(cliente, pessoa, "sem_permissao"):
        # O papel não tem a funcionalidade Histórico: a área não abre, mesmo com a concessão.
        assert cliente.get("/api/v1/historico/resumo", params={"dias": 2}).status_code == 403
    analista, _ = _usuario(sessao, "analista_historico")
    sessao.execute(text("""UPDATE roles SET funcionalidades = '{"painel": "ver", "historico": "ver"}'::jsonb"""
                        " WHERE slug = 'analista_historico'"))
    sessao.commit()
    _conceder(sessao, a2, analista, ["ver_execucoes"])
    with como(cliente, analista, "analista_historico"):
        dela = cliente.get("/api/v1/historico/resumo", params={"dias": 2}).json()
        assert dela["total"] == 1 and dela["concluidas"] == 1  # papel abre a área; o time/concessão diz quais automações
    assert cliente.get("/api/v1/historico/resumo", params={"dias": 0}).status_code == 422


def test_filtros_valem_para_todo_o_periodo_e_nao_so_para_as_mais_recentes(cliente, sessao) -> None:
    """28/12/2026: automação e busca eram filtradas depois de ler as 120 mais recentes; quem rodou pouco sumia."""
    rara, v_rara = automacao(sessao)
    muita, v_muita = automacao(sessao)
    m = maquina(sessao, f"HIST-{uuid.uuid4().hex[:4]}")
    agora = datetime.now(UTC) + timedelta(days=2)  # mais novas que as dos outros testes do banco
    antiga = _rodou(sessao, v_rara, m, rara, agora - timedelta(days=3), ["EMPRESA-ZETA-77"])
    for n in range(130):
        _rodou(sessao, v_muita, m, muita, agora - timedelta(minutes=n), [f"c{n}"])
    parcial = _rodou(sessao, v_rara, m, rara, agora - timedelta(days=1), [])
    esgotada = _rodou(sessao, v_rara, m, rara, agora - timedelta(days=2), [])
    sessao.execute(text("UPDATE orchestration_executions SET status = 'partially_succeeded' WHERE id = :e"), {"e": parcial})
    sessao.execute(text("UPDATE orchestration_executions SET status = 'timed_out' WHERE id = :e"), {"e": esgotada})
    sessao.commit()

    def ids(**filtros) -> list[str]:
        resposta = cliente.get("/api/v1/historico", params={"dias": 30, **filtros})
        assert resposta.status_code == 200, resposta.text
        return [l["execucao_id"] for l in resposta.json()["execucoes"]]

    assert ids(automacao=rara) == [parcial, esgotada, antiga]
    assert ids(busca="zeta-77") == [antiga]  # pelo item, sem diferença de maiúsculas
    nome = sessao.execute(text("SELECT name FROM automations WHERE id = :a"), {"a": rara}).scalar_one()
    assert set(ids(busca=nome[-8:])) == {parcial, esgotada, antiga}  # pelo nome da automação
    assert antiga not in ids(busca="%")  # % é texto, não curinga que traz tudo
    # Situação em grupo, igual aos números do topo.
    assert ids(automacao=rara, situacao="concluidas") == [parcial, antiga]
    assert ids(automacao=rara, situacao="com_falha") == [esgotada]
    # O resumo acompanha a busca.
    resumo = cliente.get("/api/v1/historico/resumo", params={"dias": 30, "busca": "zeta-77"}).json()
    assert (resumo["total"], resumo["concluidas"]) == (1, 1)
    # Paginação: o cursor continua de onde parou, sem repetir nem pular.
    primeira = cliente.get("/api/v1/historico", params={"dias": 30, "automacao": muita, "limite": 50}).json()
    segunda = cliente.get("/api/v1/historico", params={"dias": 30, "automacao": muita, "limite": 100,
                                                       "antes": primeira["cursor"]}).json()
    vistas = [l["execucao_id"] for l in primeira["execucoes"] + segunda["execucoes"]]
    assert len(vistas) == len(set(vistas)) == 130 and segunda["cursor"] is None
