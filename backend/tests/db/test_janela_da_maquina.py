"""A janela da máquina (ADR-033, Fase 5 etapa 5): a página compacta do Portal que o Portal Biason abre na máquina.

Só aquela máquina: as automações que ela roda (versão publicada assinada, pelo Agent; ou instância direta aprovada nela)
e que a pessoa vê; o que roda nela e a fila dela. Executar daqui prende cada job à máquina.
"""

from __future__ import annotations

from sqlalchemy import text

from tests.db.semente import automacao, publicar
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_execucao import _agent_com_sessao, _automacao_com_pacote


def test_janela_mostra_so_o_que_esta_maquina_roda_e_prende_o_executar_a_ela(cliente, sessao) -> None:
    assinada, versao_assinada, _, _, _ = _automacao_com_pacote(sessao)  # publicada e assinada: o Agent roda
    sem_assinatura, versao_sem = automacao(sessao)
    publicar(sessao, versao_sem)
    sessao.execute(text("DELETE FROM catalogo_publicacoes WHERE automation_version_id = :v"), {"v": versao_sem})
    sessao.commit()  # publicada, mas sem a publicação assinada: o Agent não roda
    ag, _ = _agent_com_sessao(cliente, sessao)
    outra, _ = _agent_com_sessao(cliente, sessao)

    janela = cliente.get(f"/api/v1/janela/{ag.agent_id}")
    assert janela.status_code == 200, janela.text
    dados = janela.json()
    assert dados["maquina"]["id"] == ag.machine_id and dados["maquina"]["executa"] is True
    ids = {a["id"] for a in dados["automacoes"]}
    assert assinada in ids and sem_assinatura not in ids, ids
    assert next(a for a in dados["automacoes"] if a["id"] == assinada)["pode_executar"] is True
    assert cliente.get("/api/v1/janela/agt_que_nao_existe").status_code == 404

    # Executar pela janela: o mesmo pedido do Executar, preso a esta máquina.
    chave = f"J{assinada}01"
    criado = cliente.post(f"/api/v1/automations/{assinada}/itens", json={"chave": chave, "rotulo": "Empresa da janela"})
    assert criado.status_code in (201, 409), criado.text
    pedido = cliente.post(f"/api/v1/automations/{assinada}/itens/pedir-execucao",
                          json={"chaves": [chave], "parametros": {}, "maquina_id": ag.machine_id})
    assert pedido.status_code == 201, pedido.text
    jobs = [j["job_id"] for j in pedido.json()["jobs"]]
    presas = sessao.execute(text("SELECT DISTINCT required_machine_id FROM task_executions WHERE id = ANY(:j)"), {"j": jobs}).scalars().all()
    assert presas == [ag.machine_id], presas

    # A outra máquina não vê a fila desta; a sem assinatura não roda aqui; máquina inexistente é recusada.
    assert all(j["maquina_id"] == outra.machine_id for j in cliente.get(f"/api/v1/janela/{outra.agent_id}").json()["fila"])
    assert cliente.post(f"/api/v1/automations/{sem_assinatura}/itens", json={"chave": chave, "rotulo": "x"}).status_code in (201, 409)
    for maquina, automacao_id in ((ag.machine_id, sem_assinatura), ("mch_inexistente", assinada)):
        recusa = cliente.post(f"/api/v1/automations/{automacao_id}/itens/pedir-execucao",
                              json={"chaves": [chave], "parametros": {}, "maquina_id": maquina})
        assert recusa.status_code == 422 and "não roda esta automação" in recusa.text, recusa.text
    print(f"\njanela: {len(ids)} automação(ões) que esta máquina roda; executar preso a ela ({len(jobs)} job(s))")
