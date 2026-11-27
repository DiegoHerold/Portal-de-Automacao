"""Entrada do job (parâmetros e itens): a mesma nos dois modos.

Caracterização: congela a saída de ``SqlAlchemyDirectDeliveryReader.tentativa_pendente`` (o que o
modo direto, em produção, recebe em ``GET /direto/jobs/proximo``) antes e depois de a montagem dos
itens virar a função pura ``entrada_do_job`` (Pacote D). Qualquer diferença aqui quebra a Integração
Contábil: não ajuste o esperado para fazer passar.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from modules.dispatch.infrastructure.repositories.sqlalchemy_job_tokens import SqlAlchemyDirectDeliveryReader
from tests.db.semente import automacao, execucao, instancia_direta, maquina, tentativa_direta

RETOMADA = {"execucao_anterior": "exe_anterior01", "situacao_anterior": "erro", "etapas_concluidas": ["trocar_empresa"]}


def _job_direto(sessao, *, parametros: dict[str, Any], entrada: dict[str, Any],
                itens_da_tabela: list[tuple[str, str | None]] = ()) -> tuple[str, str, str, str]:
    """Job rodando no modo direto, com a tentativa reservada (committed, sem evento).
    Devolve (instância, tentativa, job, execução)."""
    automation_id, version_id = automacao(sessao)
    machine_id = maquina(sessao)
    instancia = instancia_direta(sessao, automation_id, machine_id)
    execution_id, job_id = execucao(sessao, version_id, datetime.now(UTC))
    sessao.execute(text("UPDATE task_executions SET parameters = CAST(:p AS jsonb), input = CAST(:e AS jsonb) WHERE id = :j"),
                   {"p": json.dumps(parametros), "e": json.dumps(entrada), "j": job_id})
    for chave, rotulo in itens_da_tabela:
        sessao.execute(text(
            "INSERT INTO execution_items (id, execution_id, task_execution_id, automation_id, item_key, label, group_key,"
            " configuration, work_signature, status) VALUES (:i, :e, :t, :a, :k, :l, :k, '{}'::jsonb, '', 'pendente')"),
            {"i": f"itm_{uuid.uuid4().hex}", "e": execution_id, "t": job_id, "a": automation_id, "k": chave, "l": rotulo})
    sessao.commit()
    attempt_id, _ = tentativa_direta(sessao, job_id, instancia, machine_id)
    return instancia, attempt_id, job_id, execution_id


def test_saida_com_itens_na_tabela_e_retrato_do_pedido(sessao) -> None:
    entrada = {"itens": ["5081", "100", "200", "999"], "dados_dos_itens": [
        {"chave": "100", "rotulo": "Empresa 100", "grupo": "100", "configuracao": {"separar_por_custo": True},
         "atributos": {"codigo": "100", "matriz_codigo": "100"}},
        {"chave": "5081", "rotulo": "Empresa 5081", "grupo": "100", "configuracao": None, "atributos": None,
         "retomada": RETOMADA},
        {"chave": "200", "rotulo": "Duzentos", "grupo": None, "retomada": None},
        "não é item",
    ]}
    instancia, attempt_id, job_id, execution_id = _job_direto(
        sessao, parametros={"competencia": "11/2026", "lista": [1, 2], "aninhado": {"a": None}}, entrada=entrada,
        itens_da_tabela=[("5081", "Empresa 5081 (tabela)"), ("100", "Empresa 100"), ("200", None), ("999", "Sem retrato")])

    saida = SqlAlchemyDirectDeliveryReader(sessao).tentativa_pendente(instancia)

    assert saida == {
        "attempt_id": attempt_id, "attempt_number": 1, "job_id": job_id, "execution_id": execution_id,
        "parametros": {"competencia": "11/2026", "lista": [1, 2], "aninhado": {"a": None}},
        "itens": [
            {"chave": "100", "rotulo": "Empresa 100", "grupo": "100", "configuracao": {"separar_por_custo": True},
             "atributos": {"codigo": "100", "matriz_codigo": "100"}},
            {"chave": "200", "rotulo": None, "grupo": None, "configuracao": {}, "atributos": {}},
            {"chave": "5081", "rotulo": "Empresa 5081 (tabela)", "grupo": "100", "configuracao": {}, "atributos": {},
             "retomada": RETOMADA},
            {"chave": "999", "rotulo": "Sem retrato", "grupo": None, "configuracao": {}, "atributos": {}},
        ],
    }
    assert [list(i) for i in saida["itens"]][2] == ["chave", "rotulo", "grupo", "configuracao", "atributos", "retomada"]


def test_saida_sem_itens_na_tabela_devolve_o_retrato_como_veio(sessao) -> None:
    entrada = {"dados_dos_itens": [{"chave": "7", "rotulo": "Sete", "configuracao": None, "extra": 1}, "lixo", {"chave": "8"},
                                   {"chave": 9, "grupo": "7"}]}
    instancia, attempt_id, job_id, execution_id = _job_direto(sessao, parametros={}, entrada=entrada)

    saida = SqlAlchemyDirectDeliveryReader(sessao).tentativa_pendente(instancia)

    assert saida == {
        "attempt_id": attempt_id, "attempt_number": 1, "job_id": job_id, "execution_id": execution_id, "parametros": {},
        "itens": [{"chave": "7", "rotulo": "Sete", "configuracao": None, "extra": 1}, {"chave": "8"},
                  {"chave": 9, "grupo": "7"}],
    }


def test_saida_usa_itens_quando_nao_ha_retrato_e_ignora_lista_de_chaves(sessao) -> None:
    com_itens, *_ = _job_direto(sessao, parametros={"x": 1}, entrada={"itens": [{"chave": "a"}, {"chave": "b", "grupo": "a"}]})
    so_chaves, *_ = _job_direto(sessao, parametros={"x": 2}, entrada={"itens": ["a", "b"], "dados_dos_itens": []})
    vazio, *_ = _job_direto(sessao, parametros={"x": 3}, entrada={})
    leitor = SqlAlchemyDirectDeliveryReader(sessao)

    assert leitor.tentativa_pendente(com_itens)["itens"] == [{"chave": "a"}, {"chave": "b", "grupo": "a"}]
    assert leitor.tentativa_pendente(so_chaves)["itens"] == []
    assert leitor.tentativa_pendente(vazio)["itens"] == []
    assert leitor.tentativa_pendente(vazio)["parametros"] == {"x": 3}


def test_saida_some_depois_do_primeiro_evento(sessao) -> None:
    instancia, attempt_id, job_id, _ = _job_direto(sessao, parametros={}, entrada={})
    leitor = SqlAlchemyDirectDeliveryReader(sessao)
    assert leitor.tentativa_pendente(instancia)["attempt_id"] == attempt_id
    assert leitor.tentativa_pendente("dri_de_outra_instancia") is None
    sessao.execute(text(
        "INSERT INTO execution_events (id, execution_attempt_id, task_execution_id, execution_id, event_sequence, event_type,"
        " level, occurred_at, payload, executor_type) SELECT :i, a.id, a.task_execution_id, t.execution_id, 1, 'log', 'INFO',"
        " now(), '{}'::jsonb, 'direct' FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
        " WHERE a.id = :a"), {"i": f"evt_{uuid.uuid4().hex}", "a": attempt_id})
    sessao.commit()
    assert leitor.tentativa_pendente(instancia) is None
