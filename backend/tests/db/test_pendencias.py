"""Pendências com "Continuar processo" (13/11/2026) no PostgreSQL e pela API real.

Item em atenção vira pendência; o e-mail da automação ganha o botão; continuar põe na Fila uma
execução só com o item; o segundo clique (ou outro caminho) diz quem já continuou; sem e-mail da
automação, o Portal avisa quem pediu; rodar o item de novo fecha a pendência."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from tests.db.semente import Roteiro
from tests.db.test_comunicacao import _rodando
from tests.db.test_correio import Carteiro
from tests.db.test_fase4_acompanhar import como
from tests.db.test_fase6_notificacoes_retencao import _conceder, _usuario
from tests.db.test_modo_direto_inscricao import admin  # noqa: F401 - fixture


def _atencao(cliente, job_id: str, cab_job: dict, item: str, concluir: bool = True) -> None:
    roteiro = Roteiro(datetime.now(UTC)).emitir("execucao.iniciada").emitir("item.iniciado", item=item)
    roteiro.emitir("atencao", item=item, motivo="2 rubricas a parametrizar")
    roteiro.emitir("item.concluido", item=item, situacao="atencao")
    if concluir:
        roteiro.emitir("execucao.concluida", situacao="atencao")
    r = cliente.post(f"/api/v1/direto/jobs/{job_id}/eventos", json={"eventos": roteiro.eventos[2:]}, headers=cab_job)
    assert r.status_code == 200 and r.json()["recusados"] == [], r.text


def test_email_da_automacao_com_botao_e_continuar_uma_vez(cliente, sessao, admin, monkeypatch) -> None:
    import modules.telemetry.infrastructure.email_graph as graph

    carteiro = Carteiro()
    monkeypatch.setattr(graph, "montar_carteiro", lambda settings: carteiro)
    _, _, execution_id, job_id, _, cab_job = _rodando(cliente, sessao, admin, "9301")
    _atencao(cliente, job_id, cab_job, "9301", concluir=False)
    cliente.post("/api/v1/emails/dominios", json={"dominio": "cliente-pend.com.br"})
    email = cliente.post(f"/api/v1/direto/jobs/{job_id}/emails", headers=cab_job, json={
        "para": ["analista@cliente-pend.com.br"], "assunto": "Folha 10/2026: rubricas a parametrizar",
        "html": "<p>Parametrize:</p>{{continuar}}<p>Obrigado</p>", "continuar": ["9301"]})
    assert email.status_code == 201, email.text
    corpo = carteiro.enviados[0]["html"]
    link = re.search(r"href='([^']+/pendencias/(pav_[0-9a-f]+))'", corpo)
    assert link and corpo.index("Parametrize") < corpo.index("Resolver pendência") < corpo.index("Obrigado")
    aviso = link.group(2)
    _atencao(cliente, job_id, cab_job, "9301")  # os mesmos eventos de novo (idempotentes) e o fim da execução

    lista = cliente.get("/api/v1/pendencias").json()["execucoes"]
    grupo = next(g for g in lista if g["execucao_id"] == execution_id)
    assert [(i["item"], i["situacao"], i["motivo"]) for i in grupo["itens"]] == [("9301", "aguardando", "2 rubricas a parametrizar")]
    visto = cliente.get(f"/api/v1/pendencias/avisos/{aviso}").json()
    assert visto["aguardando"] == 1 and visto["pode_continuar"] is True and visto["resolucao"] is None

    # Quem não pode executar não continua; quem não vê a automação nem vê a pendência.
    pessoa, _ = _usuario(sessao, "sem_permissao")
    with como(cliente, pessoa, "sem_permissao"):
        assert cliente.get(f"/api/v1/pendencias/avisos/{aviso}").status_code == 404
        assert cliente.post(f"/api/v1/pendencias/avisos/{aviso}/continuar").status_code == 403

    continuado = cliente.post(f"/api/v1/pendencias/avisos/{aviso}/continuar")
    assert continuado.status_code == 200, continuado.text
    nova = continuado.json()["execucao_id"]
    assert continuado.json()["itens"] == ["9301"] and nova != execution_id
    linha = sessao.execute(text("SELECT origin, requested_by, input FROM orchestration_executions WHERE id = :e"), {"e": nova}).one()
    assert linha.origin == "pendencia" and linha.requested_by == "1" and linha.input["itens"] == ["9301"]
    rotulo = sessao.execute(text("SELECT input FROM task_executions WHERE execution_id = :e"), {"e": nova}).scalar_one()
    assert rotulo["dados_dos_itens"][0]["rotulo"] == "Empresa 9301"  # o retrato do pedido original

    # O botão vale uma vez: de novo (pelo e-mail ou pelo Portal), diz quem já continuou.
    for url in (f"/api/v1/pendencias/avisos/{aviso}/continuar", f"/api/v1/pendencias/execucoes/{execution_id}/continuar"):
        de_novo = cliente.post(url)
        assert de_novo.status_code == 409, de_novo.text
        assert de_novo.json()["resolucao"]["resolvida_via"] == "email"
        assert de_novo.json()["resolucao"]["continuacao_execucao_id"] == nova
    assert cliente.get(f"/api/v1/pendencias/avisos/{aviso}").json()["pode_continuar"] is False
    auditoria = sessao.execute(text("SELECT after FROM audit_events WHERE action = 'pendencia.continuada' AND resource_id = :e"),
                               {"e": execution_id}).scalar_one()
    assert auditoria["via"] == "email" and auditoria["nova_execucao"] == nova
    print("\npendências: e-mail da automação com o botão no lugar marcado; continuar uma vez; segunda vez 409 com quem e "
          "quando; sem permissão 403")


def test_sem_email_da_automacao_o_portal_avisa_quem_pediu_e_outra_execucao_fecha(cliente, sessao, admin, monkeypatch) -> None:
    import modules.telemetry.infrastructure.email_graph as graph
    from modules.orchestration.pendencias.api import pendencias

    carteiro = Carteiro()
    monkeypatch.setattr(graph, "montar_carteiro", lambda settings: carteiro)
    sessao.execute(text("UPDATE users SET email = 'gestor-pend@biason.net', is_active = true WHERE id = 1"))
    sessao.commit()
    _, _, execution_id, job_id, _, cab_job = _rodando(cliente, sessao, admin, "9302")
    _atencao(cliente, job_id, cab_job, "9302")

    servico = pendencias(sessao)
    assert servico.avisar_por_padrao()["avisados"] == 0  # espera um pouco: a automação ainda pode mandar o dela
    sessao.commit()
    servico._agora = lambda: datetime.now(UTC) + timedelta(minutes=2)
    assert servico.avisar_por_padrao()["avisados"] == 1
    sessao.commit()
    enviado = next(e for e in carteiro.enviados if "aguardando você" in e["assunto"])
    assert enviado["para"] == ["gestor-pend@biason.net"] and "Resolver pendência" in enviado["html"]
    assert "2 rubricas a parametrizar" in enviado["html"]
    assert servico.avisar_por_padrao()["avisados"] == 0  # um aviso só
    sessao.commit()

    # O item rodou de novo pelo Executar: a pendência fecha e o botão não continua mais.
    pedido = cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": admin.version_id,
                                                         "itens": [{"chave": "9302", "rotulo": "Empresa 9302"}]})
    assert pedido.status_code == 201
    situacao = cliente.get(f"/api/v1/pendencias/execucoes/{execution_id}").json()
    assert situacao["aguardando"] == 0 and situacao["resolucao"]["situacao"] == "substituida"
    assert situacao["resolucao"]["resolvida_via"] == "outra_execucao"
    assert cliente.post(f"/api/v1/pendencias/execucoes/{execution_id}/continuar").status_code == 409
    print("\npendências: sem e-mail da automação, o Portal avisa quem pediu (uma vez); rodar o item de novo fecha a pendência")


RUBRICAS = {"chave": "rubricas_ignoradas", "rotulo": "Rubricas ignoradas", "tipo": "json",
            "estrutura": [{"chave": "codigo", "rotulo": "Rubrica", "tipo": "inteiro", "obrigatorio": True},
                          {"chave": "descricao", "rotulo": "Descrição", "tipo": "texto"}]}
IGNORAR = {"id": "ignorar", "rotulo": "Ignorar", "tipo": "adicionar_a_lista", "lista": "rubricas_ignoradas", "coluna": "codigo"}


def test_tabela_da_atencao_e_ignorar_grava_no_cadastro_do_item(cliente, sessao, admin) -> None:
    base = f"/api/v1/automations/{admin.automation_id}"
    assert cliente.put(f"{base}/formulario", json={"entrada": [], "colunas": [RUBRICAS]}).status_code == 200
    criado = cliente.post(f"{base}/itens", json={"chave": "9303", "rotulo": "Empresa 9303",
                                                 "atributos": {"rubricas_ignoradas": [{"codigo": "10", "descricao": "Já estava"}]}})
    assert criado.status_code == 201, criado.text
    assert criado.json()["atributos"]["rubricas_ignoradas"] == [{"codigo": 10, "descricao": "Já estava"}]  # tela manda texto

    _, _, execution_id, job_id, _, cab_job = _rodando(cliente, sessao, admin, "9303")
    linhas = [{"codigo": 450, "descricao": "Ajuda de custo", "custos": "1, 2"},
              {"codigo": 10, "descricao": "Já estava", "custos": ""},
              {"codigo": 77, "descricao": "Prêmio", "custos": "3"}]
    roteiro = Roteiro(datetime.now(UTC)).emitir("execucao.iniciada").emitir("item.iniciado", item="9303")
    roteiro.emitir("atencao", item="9303", motivo="3 rubricas a parametrizar", acoes=[IGNORAR],
                   tabela={"colunas": [{"chave": "codigo", "titulo": "Rubrica"}, {"chave": "descricao", "titulo": "Descrição"}],
                           "linhas": linhas})
    roteiro.emitir("item.concluido", item="9303", situacao="atencao").emitir("execucao.concluida", situacao="atencao")
    r = cliente.post(f"/api/v1/direto/jobs/{job_id}/eventos", json={"eventos": roteiro.eventos[2:]}, headers=cab_job)
    assert r.status_code == 200 and r.json()["recusados"] == [], r.text

    def item() -> dict:
        grupo = next(g for g in cliente.get("/api/v1/pendencias").json()["execucoes"] if g["execucao_id"] == execution_id)
        return grupo["itens"][0]

    visto = item()
    assert visto["tabela"]["linhas"] == linhas and visto["acoes"] == [
        {"id": "ignorar", "rotulo": "Ignorar", "lista": "rubricas_ignoradas", "no_grupo": False, "feitas": [1]}]

    url = f"/api/v1/pendencias/execucoes/{execution_id}/itens/9303/acoes/ignorar"
    feito = cliente.post(url, json={"linhas": [0]})
    assert feito.status_code == 200, feito.text
    assert feito.json() == {"item": "9303", "lista": "rubricas_ignoradas", "acrescentados": 1, "ja_estavam": 0}
    assert item()["acoes"][0]["feitas"] == [0, 1]
    tudo = cliente.post(url, json={})  # sem linhas: todas; só a que faltava entra
    assert tudo.json()["acrescentados"] == 1 and tudo.json()["ja_estavam"] == 2
    atributos = cliente.get(f"{base}/itens?busca=9303").json()["itens"][0]["atributos"]
    assert atributos["rubricas_ignoradas"] == [{"codigo": 10, "descricao": "Já estava"},
                                               {"codigo": 450, "descricao": "Ajuda de custo"},
                                               {"codigo": 77, "descricao": "Prêmio"}]  # sem a coluna "custos" da tabela
    auditoria = sessao.execute(text("SELECT actor_id, after FROM audit_events WHERE action = 'automacao.item.alterado' "
                                    "AND resource_id = :r ORDER BY occurred_at"), {"r": f"{admin.automation_id}:9303"}).all()
    assert [a.after["via"] for a in auditoria] == [f"pendencia:{execution_id}"] * 2 and auditoria[0].actor_id == "1"

    assert cliente.post(url, json={"linhas": [9]}).status_code == 422
    assert cliente.post(f"/api/v1/pendencias/execucoes/{execution_id}/itens/9303/acoes/outra", json={}).status_code == 404
    # Quem vê a execução mas não edita itens vê a tabela, sem a ação; e não consegue gravar.
    pessoa, _ = _usuario(sessao, "operador_pend")
    _conceder(sessao, admin.automation_id, pessoa, ["ver_execucoes"])
    sessao.commit()
    with como(cliente, pessoa, "operador_pend"):
        visto = item()
        assert visto["tabela"]["linhas"] == linhas and "acoes" not in visto
        # 17/12/2026: a tela diz por que a ação da automação não aparece, e o que fazer.
        assert "Ignorar: para usar, você precisa poder resolver as pendências (ou editar os itens) desta automação" \
            in visto["acoes_indisponiveis"]
        assert cliente.post(url, json={}).status_code == 403

    # O item saiu do cadastro: não há onde gravar, e a pendência diz isso (em vez de só esconder Ignorar).
    sessao.execute(text("UPDATE automation_items SET chave = '9303-fora' WHERE automation_id = :a AND chave = '9303'"),
                   {"a": admin.automation_id})
    sessao.commit()
    fora = item()
    assert "acoes" not in fora and "não está no cadastro desta automação" in fora["acoes_indisponiveis"]
    sessao.execute(text("UPDATE automation_items SET chave = '9303' WHERE automation_id = :a AND chave = '9303-fora'"),
                   {"a": admin.automation_id})
    sessao.commit()

    # Continuar usa o cadastro atual: a execução nova leva as rubricas ignoradas acrescentadas.
    nova = cliente.post(f"/api/v1/pendencias/execucoes/{execution_id}/continuar").json()["execucao_id"]
    dados = sessao.execute(text("SELECT input FROM task_executions WHERE execution_id = :e"), {"e": nova}).scalar_one()
    assert [r["codigo"] for r in dados["dados_dos_itens"][0]["atributos"]["rubricas_ignoradas"]] == [10, 450, 77]
    print("\npendências: a tabela da atenção aparece; Ignorar grava a rubrica na lista do item (sem repetir), com"
          " auditoria; sem editar itens, 403; continuar leva o cadastro novo")


CONTAS = [{"valor": "1101", "rotulo": "Caixa"}, {"valor": "2201", "rotulo": "Salários a pagar"}]


def _com_formulario(cliente, sessao, admin, chave: str, formulario: dict) -> str:
    """Uma execução que terminou em atenção com formulário (2 rubricas); devolve a execução."""
    _, _, execution_id, job_id, _, cab_job = _rodando(cliente, sessao, admin, chave)
    linhas = [{"codigo": 450, "descricao": "Ajuda de custo"}, {"codigo": 77, "descricao": "Prêmio"}]
    roteiro = Roteiro(datetime.now(UTC)).emitir("execucao.iniciada").emitir("item.iniciado", item=chave)
    roteiro.emitir("atencao", item=chave, motivo="2 rubricas sem conta", acoes=[IGNORAR], formulario=formulario,
                   tabela={"colunas": [{"chave": "codigo", "titulo": "Rubrica"}, {"chave": "descricao", "titulo": "Descrição"}],
                           "linhas": linhas})
    roteiro.emitir("item.concluido", item=chave, situacao="atencao").emitir("execucao.concluida", situacao="atencao")
    r = cliente.post(f"/api/v1/direto/jobs/{job_id}/eventos", json={"eventos": roteiro.eventos[2:]}, headers=cab_job)
    assert r.status_code == 200 and r.json()["recusados"] == [], r.text
    return execution_id


def _pendente(cliente, execution_id: str) -> dict:
    return next(g for g in cliente.get("/api/v1/pendencias").json()["execucoes"] if g["execucao_id"] == execution_id)


def test_formulario_da_automacao_vira_tela_rascunho_cadastro_e_continuacao(cliente, sessao, admin) -> None:
    """ADR-080: a automação declara os campos e o destino; a pessoa salva um rascunho, o Portal confere tudo antes de
    continuar (opções, obrigatórios) e grava na lista do item; uma linha ignorada não precisa do formulário."""
    base = f"/api/v1/automations/{admin.automation_id}"
    colunas = [{**RUBRICAS, "estrutura": [*RUBRICAS["estrutura"], {"chave": "debito", "rotulo": "Débito", "tipo": "texto"}]}]
    parametrizadas = {**colunas[0], "chave": "rubricas_parametrizadas", "rotulo": "Rubricas parametrizadas"}
    assert cliente.put(f"{base}/formulario", json={"entrada": [], "colunas": [*colunas, parametrizadas]}).status_code == 200
    assert cliente.post(f"{base}/itens", json={"chave": "9401", "rotulo": "Empresa 9401", "atributos": {}}).status_code == 201
    execution_id = _com_formulario(cliente, sessao, admin, "9401", {
        "titulo": "Rubricas sem conta", "orientacao": "Escolha a conta de débito.", "contexto": {"Empresa": "9401"},
        "campos": [{"chave": "debito", "titulo": "Conta de débito", "tipo": "escolha", "obrigatorio": True, "opcoes": CONTAS}],
        "destino": {"tipo": "lista_do_item", "lista": "rubricas_parametrizadas", "chave": "codigo"}})

    grupo = _pendente(cliente, execution_id)
    item = grupo["itens"][0]
    assert grupo["pode_cancelar"] is True and item["formulario"]["titulo"] == "Rubricas sem conta"
    assert item["formulario"]["campos"][0]["opcoes"] == CONTAS and item["respostas"] == {}

    url = f"/api/v1/pendencias/execucoes/{execution_id}"
    # Rascunho: confere só o preenchido; opção que a automação não mandou é recusada, com a linha e o campo.
    recusa = cliente.put(f"{url}/itens/9401/respostas", json={"respostas": {"0": {"debito": "9999"}}})
    assert recusa.status_code == 422 and recusa.json()["error"]["code"] == "RESPOSTAS_INVALIDAS"
    assert recusa.json()["error"]["details"]["erros"] == {"9401": {"0": {"debito": "Conta de débito: escolha uma das opções da lista."}}}
    assert cliente.put(f"{url}/itens/9401/respostas", json={"respostas": {"0": {"debito": "2201"}}}).status_code == 200
    assert _pendente(cliente, execution_id)["itens"][0]["respostas"] == {"0": {"debito": "2201"}}

    # Continuar sem a segunda linha: diz qual campo falta e nada é gravado nem enfileirado.
    falta = cliente.post(f"{url}/continuar", json={})
    assert falta.status_code == 422 and falta.json()["error"]["details"]["erros"]["9401"] == {"1": {"debito": "Conta de débito: preencha."}}
    assert "rubricas_parametrizadas" not in cliente.get(f"{base}/itens?busca=9401").json()["itens"][0]["atributos"]

    # A segunda vai para as ignoradas (ação da automação): não precisa de conta. Continuar grava a primeira no cadastro.
    assert cliente.post(f"{url}/itens/9401/acoes/ignorar", json={"linhas": [1]}).status_code == 200
    ok = cliente.post(f"{url}/continuar", json={})
    assert ok.status_code == 200, ok.text
    atributos = cliente.get(f"{base}/itens?busca=9401").json()["itens"][0]["atributos"]
    assert atributos["rubricas_parametrizadas"] == [{"codigo": 450, "descricao": "Ajuda de custo", "debito": "2201"}]
    assert cliente.post(f"{url}/continuar", json={}).status_code == 409  # vale uma vez
    entrada = sessao.execute(text("SELECT input FROM task_executions WHERE execution_id = :e"),
                             {"e": ok.json()["execucao_id"]}).scalar_one()["dados_dos_itens"][0]["atributos"]
    assert entrada["rubricas_parametrizadas"][0]["debito"] == "2201" and "_respostas_da_pendencia" not in entrada


def test_resolver_pendencias_grava_so_o_que_a_pendencia_pede(cliente, sessao, admin) -> None:
    """ADR-081: com "resolver pendências" (e só "ver execuções" além dela), a pessoa usa o Ignorar, salva o rascunho e
    continua um formulário que grava no cadastro; mas não edita o cadastro pela aba Itens nem pede execução nova."""
    base = f"/api/v1/automations/{admin.automation_id}"
    colunas = [{**RUBRICAS, "estrutura": [*RUBRICAS["estrutura"], {"chave": "debito", "rotulo": "Débito", "tipo": "texto"}]}]
    parametrizadas = {**colunas[0], "chave": "rubricas_parametrizadas", "rotulo": "Rubricas parametrizadas"}
    assert cliente.put(f"{base}/formulario", json={"entrada": [], "colunas": [*colunas, parametrizadas]}).status_code == 200
    assert cliente.post(f"{base}/itens", json={"chave": "9501", "rotulo": "Empresa 9501", "atributos": {}}).status_code == 201
    execution_id = _com_formulario(cliente, sessao, admin, "9501", {
        "campos": [{"chave": "debito", "titulo": "Conta de débito", "tipo": "escolha", "obrigatorio": True, "opcoes": CONTAS}],
        "destino": {"tipo": "lista_do_item", "lista": "rubricas_parametrizadas", "chave": "codigo"}})
    url = f"/api/v1/pendencias/execucoes/{execution_id}"

    pessoa, _ = _usuario(sessao, "operator")
    _conceder(sessao, admin.automation_id, pessoa, ["resolver_pendencias"])
    with como(cliente, pessoa, "operador_resolve"):
        grupo = _pendente(cliente, execution_id)
        item = grupo["itens"][0]
        assert grupo["pode_continuar"] is True and grupo["pode_cancelar"] is True
        assert [a["id"] for a in item["acoes"]] == ["ignorar"] and "acoes_indisponiveis" not in item
        # O cadastro inteiro continua fechado: nem editar o item, nem criar outro.
        assert cliente.put(f"{base}/itens/9501", json={"rotulo": "Outro nome", "atributos": {}}).status_code == 403
        assert cliente.post(f"{base}/itens", json={"chave": "9599", "rotulo": "X", "atributos": {}}).status_code == 403
        # O que a pendência pede, sim: rascunho, Ignorar (valor da tabela guardada) e continuar gravando no cadastro.
        assert cliente.put(f"{url}/itens/9501/respostas", json={"respostas": {"0": {"debito": "1101"}}}).status_code == 200
        assert cliente.post(f"{url}/itens/9501/acoes/ignorar", json={"linhas": [1]}).status_code == 200
        ok = cliente.post(f"{url}/continuar", json={})
        assert ok.status_code == 200, ok.text
    atributos = cliente.get(f"{base}/itens?busca=9501").json()["itens"][0]["atributos"]
    assert atributos["rubricas_parametrizadas"] == [{"codigo": 450, "descricao": "Ajuda de custo", "debito": "1101"}]
    assert [r["codigo"] for r in atributos["rubricas_ignoradas"]] == [77]
    quem = sessao.execute(text("SELECT DISTINCT actor_id FROM audit_events WHERE action = 'automacao.item.alterado' "
                               "AND resource_id = :r"), {"r": f"{admin.automation_id}:9501"}).scalars().all()
    assert str(pessoa) in quem  # a gravação pela pendência fica no nome de quem resolveu


def test_resposta_temporaria_vai_so_na_continuacao_e_cancelar_encerra(cliente, sessao, admin) -> None:
    """ADR-080: destino "resposta" chega só à execução de continuação (nos atributos do item, para o SDK ler) e não muda
    o cadastro. Cancelar exige motivo, encerra sem devolver o item à fila e não deixa continuar depois."""
    base = f"/api/v1/automations/{admin.automation_id}"
    formulario = {"campos": [{"chave": "confirma", "titulo": "Confirma?", "tipo": "sim_nao", "obrigatorio": True}]}
    # Primeiro os cancelamentos: continuar põe um job na fila, e a execução seguinte do teste o pegaria.
    outra = _com_formulario(cliente, sessao, admin, "9403", formulario)
    url = f"/api/v1/pendencias/execucoes/{outra}"
    assert cliente.post(f"{url}/cancelar", json={}).status_code == 422  # o motivo é obrigatório
    cancelada = cliente.post(f"{url}/cancelar", json={"motivo": "a folha foi refeita"})
    assert cancelada.status_code == 200 and cancelada.json()["situacao"] == "cancelada"
    assert all(g["execucao_id"] != outra for g in cliente.get("/api/v1/pendencias").json()["execucoes"])
    vista = cliente.get(url).json()
    assert vista["resolucao"]["situacao"] == "cancelada" and vista["itens"][0]["motivo_do_cancelamento"] == "a folha foi refeita"
    depois = cliente.post(f"{url}/continuar", json={"respostas": {"9403": {"0": {"confirma": True}}}})
    assert depois.status_code == 409 and depois.json()["resolucao"]["situacao"] == "cancelada"
    assert cliente.post(f"{url}/itens/9403/acoes/ignorar", json={}).status_code == 409
    auditoria = sessao.execute(text("SELECT after FROM audit_events WHERE action = 'pendencia.cancelada' AND resource_id = :e"),
                               {"e": outra}).scalar_one()
    assert auditoria["motivo"] == "a folha foi refeita"

    # A automação pode não deixar cancelar.
    sem_cancelar = _com_formulario(cliente, sessao, admin, "9404", {**formulario, "cancelavel": False})
    assert _pendente(cliente, sem_cancelar)["pode_cancelar"] is False
    r = cliente.post(f"/api/v1/pendencias/execucoes/{sem_cancelar}/cancelar", json={"motivo": "x"})
    assert r.status_code == 422 and "não permite cancelar" in r.json()["error"]["message"]

    execution_id = _com_formulario(cliente, sessao, admin, "9402", formulario)
    url = f"/api/v1/pendencias/execucoes/{execution_id}"
    ok = cliente.post(f"{url}/continuar", json={"respostas": {"9402": {"0": {"confirma": True}, "1": {"confirma": False}}}})
    assert ok.status_code == 200, ok.text
    atributos = sessao.execute(text("SELECT input FROM task_executions WHERE execution_id = :e"),
                               {"e": ok.json()["execucao_id"]}).scalar_one()["dados_dos_itens"][0]["atributos"]
    bloco = atributos["_respostas_da_pendencia"]
    assert bloco["execucao"] == execution_id
    assert [(linha["dados"]["codigo"], linha["respostas"]) for linha in bloco["linhas"]] == [(450, {"confirma": True}), (77, {"confirma": False})]
    assert cliente.get(f"{base}/itens?busca=9402").json()["itens"] == []  # não criou cadastro
