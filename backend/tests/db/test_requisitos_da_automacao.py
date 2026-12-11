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


def _analise_13(chave_do_smtp: str) -> dict:
    """Análise de um pacote 1.3: as variáveis declaradas no ``ambiente`` do automation.yaml, com tipo, padrão,
    validação e escopo (ADR-071)."""
    manifesto = [{"tipo": "manifesto", "arquivo": "automation.yaml"}]
    return {
        "formato": "biason-requisitos/1",
        "variaveis": [
            {"nome": "AMBIENTE", "tipo": "texto", "obrigatorio": True, "sensivel": False, "padrao": "teste",
             "validacao": {"opcoes": ["teste", "producao"]}, "escopo": "geral", "declarada": True,
             "fornecida_por": None, "na_execucao": True, "origens": manifesto},
            {"nome": "LIMITE_DE_EMPRESAS", "tipo": "inteiro", "obrigatorio": True, "sensivel": False,
             "validacao": {"minimo": 1, "maximo": 500}, "escopo": "geral", "declarada": True,
             "fornecida_por": None, "na_execucao": True, "origens": manifesto},
            {"nome": "EMAIL_ADMIN", "tipo": "email", "obrigatorio": True, "sensivel": False, "escopo": "geral",
             "declarada": True, "fornecida_por": None, "na_execucao": True, "origens": manifesto},
            {"nome": "PASTA_DOMINIO", "tipo": "caminho", "obrigatorio": True, "sensivel": False, "escopo": "maquina",
             "declarada": True, "fornecida_por": None, "na_execucao": True, "origens": manifesto},
            {"nome": "SMTP_HOST", "tipo": "texto", "obrigatorio": True, "sensivel": False, "escopo": "geral",
             "declarada": True, "fornecida_por": None, "na_execucao": True, "origens": manifesto},
            {"nome": "SMTP_SENHA", "tipo": "texto", "obrigatorio": True, "sensivel": True, "escopo": "geral",
             "declarada": True, "fornecida_por": None, "na_execucao": True, "origens": manifesto},
        ],
        "segredos": [],
        "divergencias": [{"codigo": "VARIAVEL_NAO_DECLARADA", "gravidade": "erro", "nome": "OUTRA",
                          "mensagem": "OUTRA é lida em app.py:3 e não está no ambiente do automation.yaml."}],
    }


def test_contrato_13_fonte_de_cada_variavel_tipo_padrao_e_valor_por_maquina(cliente, sessao) -> None:
    """Contrato 1.3: a pessoa só escolhe a fonte de cada variável (digitada, um segredo que existe ou um novo, o padrão,
    o valor de cada máquina); valores conferidos pelo tipo e pela validação; obrigatória não se desliga; o Agent recebe
    o padrão e o valor da sua máquina, sem `.env` na máquina."""
    import uuid

    smtp = f"smtp.teste{uuid.uuid4().hex[:6]}"
    novo = f"email.teste{uuid.uuid4().hex[:6]}"
    versao = _versao(sessao)
    sessao.execute(text("UPDATE automation_versions SET requisitos = CAST(:r AS jsonb) WHERE id = :v"),
                   {"r": json.dumps(_analise_13(smtp)), "v": versao.version_id})
    sessao.commit()
    ag, token = _maquina(cliente, sessao)
    outro, token_do_outro = _maquina(cliente, sessao)
    for maquina in (ag, outro):
        _inventario(sessao, maquina)
    _criar(cliente, versao, [ag.machine_id, outro.machine_id])
    base = f"{API}/automations/{versao.automation_id}/requisitos"
    proprio = f"ambiente.{versao.chave}"

    # Um segredo estruturado que já existe no cofre (cadastrado na tela Segredos).
    criado = cliente.post("/api/v1/segredos", json={"chave": smtp, "nome": "SMTP da Biason", "campos": [
        {"nome": "host", "oculto": False, "valor": "smtp.biason.teste"},
        {"nome": "senha", "oculto": True, "valor": "Senha-Do-Smtp-2026"}]})
    assert criado.status_code == 201, criado.text

    vista = cliente.get(base).json()
    plano = {v["nome"]: v for v in vista["plano"]["variaveis"]}
    assert plano["AMBIENTE"]["padrao"] == "teste" and plano["PASTA_DOMINIO"]["escopo"] == "maquina"
    assert plano["LIMITE_DE_EMPRESAS"]["tipo"] == "inteiro" and plano["SMTP_SENHA"]["sensivel"]
    assert vista["plano"]["divergencias"][0]["nome"] == "OUTRA"
    assert not vista["pronto"]

    # Obrigatória declarada não se desliga; fonte mal escolhida é recusada.
    desligar = cliente.put(base, json={"decisoes": {"variaveis": {"EMAIL_ADMIN": {"usar": False}}}})
    assert desligar.status_code == 422 and "obrigatória" in desligar.text
    ruim = cliente.put(base, json={"decisoes": {"variaveis": {"SMTP_HOST": {"usar": True, "fonte": {
        "tipo": "segredo", "segredo": proprio, "campo": "x"}}}}})
    assert ruim.status_code == 422

    # Fontes: AMBIENTE pelo padrão; SMTP_* de campos do segredo que existe; EMAIL_ADMIN de um segredo novo.
    decisoes = {"variaveis": {
        "AMBIENTE": {"usar": True, "fonte": {"tipo": "padrao"}},
        "SMTP_HOST": {"usar": True, "fonte": {"tipo": "segredo", "segredo": smtp, "campo": "host"}},
        "SMTP_SENHA": {"usar": True, "fonte": {"tipo": "segredo", "segredo": smtp, "campo": "senha"}},
        "EMAIL_ADMIN": {"usar": True, "fonte": {"tipo": "segredo", "segredo": novo, "campo": "admin"}},
    }}
    gravado = cliente.put(base, json={"decisoes": decisoes})
    assert gravado.status_code == 200, gravado.text
    plano = {v["nome"]: v for v in gravado.json()["plano"]["variaveis"]}
    assert plano["AMBIENTE"]["fonte"] == "padrao"
    assert (plano["SMTP_HOST"]["segredo"], plano["SMTP_HOST"]["campo"]) == (smtp, "host")
    chaves = [s["chave"] for s in gravado.json()["plano"]["segredos"]]
    assert proprio in chaves and smtp in chaves and novo in chaves
    proprio_do_plano = next(s for s in gravado.json()["plano"]["segredos"] if s["chave"] == proprio)
    assert {c["nome"] for c in proprio_do_plano["campos"]} == {"limite_de_empresas", "pasta_dominio"}
    # O segredo que já existia foi só ligado (não duplicado): nenhum valor novo.
    assert gravado.json()["segredos"][smtp]["ligado"] and gravado.json()["segredos"][smtp]["visiveis"] == {
        "host": "smtp.biason.teste"}
    assert sessao.execute(text("SELECT count(*) FROM secrets WHERE key = :k"), {"k": smtp}).scalar() == 1

    # Valores conferidos pelo tipo e pela validação do automation.yaml.
    for valores, trecho in (({proprio: {"limite_de_empresas": "muitas"}}, "inteiro"),
                            ({proprio: {"limite_de_empresas": "900"}}, "no máximo 500"),
                            ({novo: {"admin": "nao-e-email"}}, "e-mail"),
                            ({proprio: {"pasta_dominio": "C:\\Dominio"}}, "cada máquina")):
        recusado = cliente.put(base, json={"valores": valores})
        assert recusado.status_code == 422 and trecho in recusado.text, (valores, recusado.text)

    # Valores gerais (o segredo novo nasce aqui, ligado à automação) e o valor de cada máquina.
    assert cliente.put(base, json={"valores": {proprio: {"limite_de_empresas": "40"},
                                               novo: {"admin": "ti@biason.teste"}}}).status_code == 200
    vista = cliente.get(base).json()
    assert not vista["pronto"]  # falta o valor por máquina
    falta = {m["id"]: m["faltando"] for m in vista["maquinas"]}
    assert all(any("PASTA_DOMINIO" in f["variaveis"] for f in falta[m]) for m in (ag.machine_id, outro.machine_id))
    pedido = {"automation_version_id": versao.version_id, "machine_id": ag.machine_id, "itens": []}
    recusado = cliente.post(f"{API}/fila/execucoes", json=pedido)
    assert recusado.status_code == 422 and "PASTA_DOMINIO" in recusado.text, recusado.text

    assert cliente.put(base, json={"maquina_id": ag.machine_id,
                                   "valores": {proprio: {"pasta_dominio": "C:\\Dominio\\Maq1"}}}).status_code == 200
    assert cliente.put(base, json={"maquina_id": outro.machine_id,
                                   "valores": {proprio: {"pasta_dominio": "D:\\Dominio"}}}).status_code == 200
    vista = cliente.get(base).json()
    assert vista["pronto"], vista["maquinas"]
    ambiente = _ambiente(sessao, ag, versao.chave)
    assert ambiente["faltando"] == []

    entregas = {}
    for quem, tok in ((ag, token), (outro, token_do_outro)):
        resposta = cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"},
                                headers={"Authorization": f"Bearer {tok}"})
        assert resposta.status_code == 200, resposta.text
        entregas[quem.machine_id] = resposta.json()
    primeira = entregas[ag.machine_id]
    assert primeira["faltando"] == []
    assert primeira["variaveis"] == {"AMBIENTE": "teste", "LIMITE_DE_EMPRESAS": "40", "EMAIL_ADMIN": "ti@biason.teste",
                                     "PASTA_DOMINIO": "C:\\Dominio\\Maq1", "SMTP_HOST": "smtp.biason.teste",
                                     "SMTP_SENHA": "Senha-Do-Smtp-2026"}
    assert primeira["sensiveis"] == ["SMTP_SENHA"]
    assert primeira["marca"] == ambiente["marca"]
    assert entregas[outro.machine_id]["variaveis"]["PASTA_DOMINIO"] == "D:\\Dominio"
    assert "Senha-Do-Smtp-2026" not in json.dumps(ambiente)

    # Trocar a fonte do AMBIENTE (padrão → digitado) muda a marca: o Agent refaz os testes, sem republicar.
    decisoes["variaveis"]["AMBIENTE"] = {"usar": True, "fonte": {"tipo": "valor"}}
    assert cliente.put(base, json={"decisoes": decisoes, "valores": {proprio: {"ambiente": "producao"}}}).status_code == 200
    assert _ambiente(sessao, ag, versao.chave)["marca"] != ambiente["marca"]
    assert cliente.put(base, json={"valores": {proprio: {"ambiente": "homologacao"}}}).status_code == 422  # fora das opções
    resposta = cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"},
                            headers={"Authorization": f"Bearer {token}"})
    assert resposta.json()["variaveis"]["AMBIENTE"] == "producao"
    sessao.execute(text("DELETE FROM secrets WHERE key IN (:a, :b)"), {"a": smtp, "b": novo})
    sessao.commit()


def test_importar_env_variaveis_proprias_e_o_que_a_versao_nova_pede(cliente, sessao) -> None:
    """O .env colado: prévia sem valores; aplicar põe cada valor no lugar (cofre da automação ou o campo do segredo que
    já fornece a variável, sem pedir de novo), cria as variáveis novas e não sobrescreve sem ``substituir``. A variável
    acrescentada chega ao processo pelo Agent. Na versão nova, só o que mudou aparece em ``novidades``."""
    versao = _versao(sessao)
    sessao.execute(text("UPDATE automation_versions SET requisitos = CAST(:r AS jsonb) WHERE id = :v"),
                   {"r": json.dumps(_analise()), "v": versao.version_id})
    sessao.execute(text("DELETE FROM secrets WHERE key LIKE 'dominio_teste%'"))
    sessao.commit()
    ag, token = _maquina(cliente, sessao)
    _inventario(sessao, ag)
    _criar(cliente, versao, [ag.machine_id])
    base = f"{API}/automations/{versao.automation_id}/requisitos"
    texto = ("# exportado da máquina antiga\nAMBIENTE=producao\nexport DOMINIO_DB_PASSWORD=\"" + SENHA + "\"\n"
             "DOMINIO_DB_USER=folha\nPASTA_DE_SAIDA='C:\\saida' # comentário\nAPI_TOKEN=abc123\nlinha quebrada\n")

    previa = cliente.post(f"{base}/env", json={"texto": texto})
    assert previa.status_code == 200, previa.text
    assert SENHA not in previa.text and "abc123" not in previa.text and "producao" not in previa.text
    situacoes = {i["nome"]: (i["situacao"], i.get("destino"), i["sensivel"]) for i in previa.json()["itens"]}
    assert situacoes == {
        "AMBIENTE": ("preenche", "cofre da automação", False),
        "DOMINIO_DB_PASSWORD": ("preenche", "segredo dominio_teste", True),
        "DOMINIO_DB_USER": ("preenche", "segredo dominio_teste", False),
        "PASTA_DE_SAIDA": ("nova", "cofre da automação", False),
        "API_TOKEN": ("nova", "cofre da automação", True)}
    assert previa.json()["problemas"] == ["linha 7: não está no formato NOME=valor"]
    assert cliente.get(base).json()["pronto"] is False  # a prévia não grava nada

    aplicado = cliente.post(f"{base}/env", json={"texto": texto, "aplicar": True, "ignorar": ["API_TOKEN"]})
    assert aplicado.status_code == 200, aplicado.text
    corpo = aplicado.json()
    assert corpo["aplicadas"] == 4 and SENHA not in aplicado.text
    req = corpo["requisitos"]
    assert req["pronto"] is True
    extras = {e["nome"]: e for e in req["decisoes"]["extras"]}
    assert set(extras) == {"PASTA_DE_SAIDA"} and extras["PASTA_DE_SAIDA"]["obrigatorio"] is True
    assert req["segredos"]["dominio_teste"]["visiveis"] == {"usuario": "folha"}

    entrega = cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"},
                           headers={"Authorization": f"Bearer {token}"})
    assert entrega.status_code == 200, entrega.text
    assert entrega.json()["variaveis"] == {"AMBIENTE": "producao", "DOMINIO_DB_USER": "folha",
                                           "DOMINIO_DB_PASSWORD": SENHA, "PASTA_DE_SAIDA": "C:\\saida"}

    # De novo, com outro valor: sem substituir, o que já tem valor fica; com substituir, troca.
    outro = "AMBIENTE=teste\n"
    assert cliente.post(f"{base}/env", json={"texto": outro}).json()["itens"][0]["situacao"] == "ja_tem_valor"
    assert cliente.post(f"{base}/env", json={"texto": outro, "aplicar": True}).json()["aplicadas"] == 0
    assert cliente.post(f"{base}/env", json={"texto": outro, "aplicar": True, "substituir": True}).json()["aplicadas"] == 1
    entrega = cliente.post(f"{BASE}/preparos/{versao.chave}/1.0.0/ambiente", json={"para": "teste"},
                           headers={"Authorization": f"Bearer {token}"})
    assert entrega.json()["variaveis"]["AMBIENTE"] == "teste"

    # Variável acrescentada à mão pode ser opcional; inválido não grava.
    decisoes = req["decisoes"] | {"extras": [{"nome": "PASTA_DE_SAIDA", "sensivel": False, "obrigatorio": False}]}
    opcional = cliente.put(base, json={"decisoes": decisoes})
    assert opcional.status_code == 200, opcional.text
    assert next(v for v in opcional.json()["plano"]["variaveis"] if v["nome"] == "PASTA_DE_SAIDA")["obrigatorio"] is False
    assert cliente.post(f"{base}/env", json={"texto": "X=\"sem fim\n"}).json()["problemas"]
    assert cliente.post(f"{base}/env", json={"texto": "A" * 70000}).status_code == 422

    # Versão nova: a configuração continua; só a variável nova aparece como novidade.
    analise_nova = _analise()
    analise_nova["variaveis"].append({"nome": "LIMITE_DE_EMPRESAS", "sensivel": False, "obrigatorio": True,
                                      "fornecida_por": None, "na_execucao": True, "origens": []})
    sessao.execute(text(
        "INSERT INTO automation_versions (automation_id, version, manifest, runtime_id, entrypoint_type, entrypoint,"
        " artifact_bucket, artifact_object_key, artifact_size, artifact_sha256, status, published_at, requisitos)"
        " SELECT automation_id, '1.1.0', manifest, runtime_id, entrypoint_type, entrypoint, artifact_bucket,"
        " artifact_object_key, artifact_size, artifact_sha256, 'published', now() + interval '1 minute', CAST(:r AS jsonb)"
        " FROM automation_versions WHERE id = :v"), {"r": json.dumps(analise_nova), "v": versao.version_id})
    sessao.commit()
    nova = cliente.get(base).json()
    assert nova["versao"]["versao"] == "1.1.0" and nova["versao_anterior"]["versao"] == "1.0.0"
    assert nova["novidades"] == [{"nome": "LIMITE_DE_EMPRESAS", "motivo": "nova"}]
    assert [f for f in nova["faltando"]] and "LIMITE_DE_EMPRESAS" in json.dumps(nova["faltando"])
    assert nova["segredos"]["dominio_teste"]["visiveis"] == {"usuario": "folha"}  # o que já estava, continua
