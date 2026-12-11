"""Requisitos da automação (Agent 0.5.0, 10/12/2026), no PostgreSQL de teste e pela API real.

- A tela mostra o que a análise achou; a pessoa só preenche os valores (vão ao cofre, ligados à automação).
- Faltou valor obrigatório: o pedido de execução é recusado antes de enfileirar, dizendo o que preencher.
- O estado desejado leva o ``ambiente`` (nomes, de onde vem cada valor e a marca), nunca os valores; a marca muda
  quando um valor muda (o Agent refaz os testes).
- O Agent da máquina que prepara a versão recebe os valores pela rota do preparo, sem cache; outro Agent não. Cada
  entrega fica na auditoria, sem o valor.
"""

from __future__ import annotations

import json

from sqlalchemy import text

from tests.db.test_agent_cadastro import BASE, _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_distribuicao import (  # noqa: F401 - _cenario_limpo é fixture autouse
    API,
    ESTADO_DESEJADO,
    _cenario_limpo,
    _criar,
    _inventario,
    _maquina,
    _revisao,
    _ultimo_estado_desejado,
    _versao,
)
from modules.shared.infrastructure.contracts import validate_document

SENHA = "S3nh@-da-Dominio-Teste"


def _analise() -> dict:
    return {
        "formato": "biason-requisitos/1",
        "variaveis": [
            {"nome": "AMBIENTE", "sensivel": False, "obrigatorio": None, "descricao": "teste ou producao",
             "fornecida_por": None, "na_execucao": True, "origens": []},
            {"nome": "EMAIL_COPIA", "sensivel": False, "obrigatorio": False, "fornecida_por": None, "na_execucao": True,
             "origens": []},
            {"nome": "DOMINIO_DB_USER", "sensivel": False, "obrigatorio": None,
             "fornecida_por": {"segredo": "dominio_teste", "campo": "usuario"}, "na_execucao": None, "origens": []},
            {"nome": "DOMINIO_DB_PASSWORD", "sensivel": True, "obrigatorio": None,
             "fornecida_por": {"segredo": "dominio_teste", "campo": "senha"}, "na_execucao": None, "origens": []},
        ],
        "segredos": [{"chave": "dominio_teste", "campos": ["usuario", "senha"], "declarado": True, "obrigatorio": True}],
        "divergencias": [],
    }


def _ambiente(sessao, ag, chave: str) -> dict | None:
    payload = _ultimo_estado_desejado(sessao, ag.agent_id)
    assert validate_document(ESTADO_DESEJADO, payload) is None
    return next(i for i in payload["automations"] if i["key"] == chave).get("ambiente")


def test_preencher_os_valores_libera_a_execucao_e_o_agent_recebe(cliente, sessao) -> None:
    versao = _versao(sessao)
    sessao.execute(text("UPDATE automation_versions SET requisitos = CAST(:r AS jsonb) WHERE id = :v"),
                   {"r": json.dumps(_analise()), "v": versao.version_id})
    sessao.execute(text("DELETE FROM secrets WHERE key LIKE 'dominio_teste%'"))
    sessao.commit()
    ag, token = _maquina(cliente, sessao)
    outro, token_do_outro = _maquina(cliente, sessao)
    for maquina in (ag, outro):
        _inventario(sessao, maquina)
    _criar(cliente, versao, [ag.machine_id])
    base = f"{API}/automations/{versao.automation_id}/requisitos"
    proprio = f"ambiente.{versao.chave}"

    vista = cliente.get(base)
    assert vista.status_code == 200, vista.text
    corpo = vista.json()
    assert corpo["analisada"] and not corpo["pronto"]
    assert [s["chave"] for s in corpo["plano"]["segredos"]] == [proprio, "dominio_teste"]
    assert [m["id"] for m in corpo["maquinas"]] == [ag.machine_id]
    ambiente = _ambiente(sessao, ag, versao.chave)
    assert ambiente["faltando"] == [proprio, "dominio_teste"]
    assert {v["nome"] for v in ambiente["variaveis"]} == {"AMBIENTE", "EMAIL_COPIA", "DOMINIO_DB_USER", "DOMINIO_DB_PASSWORD"}

    pedido = {"automation_version_id": versao.version_id, "itens": []}
    recusado = cliente.post(f"{API}/fila/execucoes", json=pedido)
    assert recusado.status_code == 422 and "Faltam valores" in recusado.text and "AMBIENTE" in recusado.text

    # Sem valor ainda: o Agent recebe o que falta, sem valores.
    vazio = cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"},
                         headers={"Authorization": f"Bearer {token}"})
    assert vazio.status_code == 200, vazio.text
    assert vazio.json()["variaveis"] == {} and "AMBIENTE" in vazio.json()["faltando"]

    revisao = _revisao(sessao, ag.machine_id)
    gravado = cliente.put(base, json={"valores": {proprio: {"ambiente": "teste"},
                                                  "dominio_teste": {"usuario": "folha", "senha": SENHA}}})
    assert gravado.status_code == 200, gravado.text
    assert gravado.json()["pronto"] and SENHA not in gravado.text
    assert gravado.json()["segredos"]["dominio_teste"]["visiveis"] == {"usuario": "folha"}
    assert _revisao(sessao, ag.machine_id) == revisao + 1
    ambiente = _ambiente(sessao, ag, versao.chave)
    assert ambiente["faltando"] == [] and SENHA not in json.dumps(ambiente)

    entrega = cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"},
                           headers={"Authorization": f"Bearer {token}"})
    assert entrega.status_code == 200, entrega.text
    assert entrega.headers["cache-control"] == "no-store"
    assert entrega.json()["variaveis"] == {"AMBIENTE": "teste", "DOMINIO_DB_USER": "folha", "DOMINIO_DB_PASSWORD": SENHA}
    assert entrega.json()["marca"] == ambiente["marca"]  # a mesma marca do estado desejado

    # Outro Agent (máquina que não prepara a versão), sem sessão ou pedido mal feito: nada sai.
    assert cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"},
                        headers={"Authorization": f"Bearer {token_do_outro}"}).status_code == 404
    assert cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"}).status_code == 401
    assert cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "outra"},
                        headers={"Authorization": f"Bearer {token}"}).status_code == 400
    assert cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "execucao"},
                        headers={"Authorization": f"Bearer {token}"}).status_code == 400  # sem a tentativa

    sessao.expire_all()
    auditoria = sessao.execute(text("SELECT actor_type, actor_id, metadata FROM audit_events WHERE action = "
                                    "'segredo.entregue' AND actor_id = :a"), {"a": ag.agent_id}).all()
    assert {(t, m["chave"]) for t, _, m in auditoria} >= {("agent", proprio), ("agent", "dominio_teste")}
    assert SENHA not in json.dumps([m for _, _, m in auditoria])

    # Valor trocado: a marca muda (o Agent refaz os testes) e a execução segue liberada.
    assert cliente.put(base, json={"valores": {"dominio_teste": {"senha": "Outra-Senha-2027"}}}).status_code == 200
    assert _ambiente(sessao, ag, versao.chave)["marca"] != ambiente["marca"]
    liberado = cliente.post(f"{API}/fila/execucoes", json=pedido)
    assert liberado.status_code == 201, liberado.text


def test_preencher_pede_permissao_de_segredos(cliente, sessao) -> None:
    from tests.db.test_times_e_maquinas import _pessoa, com_login

    versao = _versao(sessao)
    sessao.execute(text("UPDATE automation_versions SET requisitos = CAST(:r AS jsonb) WHERE id = :v"),
                   {"r": json.dumps(_analise()), "v": versao.version_id})
    sessao.commit()
    base = f"{API}/automations/{versao.automation_id}/requisitos"
    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cab:
        assert cliente.get(base, headers=cab).status_code == 403
        assert cliente.put(base, json={"valores": {"dominio_teste": {"senha": "x"}}}, headers=cab).status_code == 403
    assert cliente.get(f"{API}/automations/999999999/requisitos").status_code == 404
