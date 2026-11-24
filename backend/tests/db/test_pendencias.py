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
    assert link and corpo.index("Parametrize") < corpo.index("Continuar processo") < corpo.index("Obrigado")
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
    assert enviado["para"] == ["gestor-pend@biason.net"] and "Continuar processo" in enviado["html"]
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
        assert cliente.post(url, json={}).status_code == 403

    # Continuar usa o cadastro atual: a execução nova leva as rubricas ignoradas acrescentadas.
    nova = cliente.post(f"/api/v1/pendencias/execucoes/{execution_id}/continuar").json()["execucao_id"]
    dados = sessao.execute(text("SELECT input FROM task_executions WHERE execution_id = :e"), {"e": nova}).scalar_one()
    assert [r["codigo"] for r in dados["dados_dos_itens"][0]["atributos"]["rubricas_ignoradas"]] == [10, 450, 77]
    print("\npendências: a tabela da atenção aparece; Ignorar grava a rubrica na lista do item (sem repetir), com"
          " auditoria; sem editar itens, 403; continuar leva o cadastro novo")
