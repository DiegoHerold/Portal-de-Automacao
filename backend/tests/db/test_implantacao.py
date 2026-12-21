"""Fase 4 (10/12/2026): implantação pelo Agent, no PostgreSQL de teste e pela API real.

- Configuração da automação (geral e por máquina): só os campos do automation.yaml, 422 por campo, auditoria só com as
  chaves e revisão nova do estado desejado só das máquinas afetadas.
- Estado desejado com ``recursos`` e a ``configuracao`` de cada versão, conferido pelo contrato.
- ``agent.implantacao.relatorio``: fica o último por máquina, chave e versão; aparece na distribuição e na máquina.
- Distribuição: ``testando`` ocupa vaga, ``aguardando_configuracao`` fica aberta sem ocupar, e a ``etapa`` de cada linha.

As máquinas são de verdade (cadastro, aprovação e sessão do Agent); andamento e relatório chegam pelo roteador do
gateway, conferidos pelo contrato.
"""

from __future__ import annotations

import copy
import json
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from modules.shared.infrastructure.contracts import catalog, validate_document
from tests.db.semente import novo
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_execucao import _rotear
from tests.db.test_distribuicao import (  # noqa: F401 - _cenario_limpo é fixture autouse
    API,
    ESTADO_DESEJADO,
    PYTHON,
    _agora,
    _andamento,
    _cenario_limpo,
    _criar,
    _detalhe,
    _inventario,
    _maquina,
    _por_maquina,
    _revisao,
    _ultimo_estado_desejado,
    _versao,
)
from tests.db.test_limites_e_limpeza import _definir_limite
from tests.db.test_times_e_maquinas import _pessoa, com_login

CAMPOS = [
    {"chave": "pasta", "rotulo": "Pasta da Domínio", "tipo": "pasta", "obrigatorio": True,
     "ajuda": "Onde a Domínio grava os arquivos."},
    {"chave": "limite", "rotulo": "Limite de empresas", "tipo": "inteiro", "padrao": 50},
    {"chave": "modo", "rotulo": "Modo", "tipo": "lista", "opcoes": ["rapido", "completo"]},
    {"chave": "ativo", "rotulo": "Ativo", "tipo": "sim_nao"},
    {"chave": "extra", "rotulo": "Extra", "tipo": "json"},
    # Com o nome de um campo de segredo: nunca vale como configuração.
    {"chave": "senha", "rotulo": "Senha", "tipo": "texto"},
]


def _com_configuracao(sessao, versao: Any, campos: list[dict[str, Any]] | None = None) -> None:
    """A versão passa a declarar ``configuracao`` (e um segredo) no automation.yaml guardado."""
    extra = {"configuracao": campos if campos is not None else CAMPOS,
             "segredos": [{"chave": "sistema", "campos": ["usuario", "senha"]}]}
    sessao.execute(text("UPDATE automation_versions SET manifest = manifest || CAST(:m AS jsonb) WHERE id = :v"),
                   {"m": json.dumps(extra), "v": versao.version_id})
    sessao.commit()


def _item_do_estado(sessao, ag: Any, chave: str) -> dict[str, Any]:
    payload = _ultimo_estado_desejado(sessao, ag.agent_id)
    assert validate_document(ESTADO_DESEJADO, payload) is None
    assert payload["recursos"] == ["inventario", "implantacao", "ambiente", "dados"]
    return next(i for i in payload["automations"] if i["key"] == chave)


def _auditorias(sessao, automation_id: int) -> list[dict[str, Any]]:
    sessao.expire_all()
    return [dict(a or {}) for (a,) in sessao.execute(text(
        "SELECT after FROM audit_events WHERE action = 'automacao.configuracao.alterada' AND resource_id = :r"
        " ORDER BY occurred_at"), {"r": str(automation_id)})]


def _relatorio(chave: str, revisao: int, situacao: str, etapas: dict[str, str], *,
               atualizada: timedelta = timedelta(), **mais: Any) -> dict[str, Any]:
    ordem = ("diagnostico", "download", "integridade", "ambiente", "pre_instalacao", "dependencias", "configuracao",
             "testes", "registro", "disponivel")
    return {"key": chave, "version": "1.0.0", "revision": revisao, "situacao": situacao,
            "iniciada_em": _agora(timedelta(minutes=-10)), "atualizada_em": _agora(atualizada),
            "etapas": [{"etapa": e, "situacao": etapas.get(e, "pendente")} for e in ordem], **mais}


# --------------------------------------------------------------------------- configuração


def test_configuracao_geral_e_da_maquina_vao_no_estado_desejado_so_das_afetadas(cliente, sessao) -> None:
    versao = _versao(sessao)
    _com_configuracao(sessao, versao)
    sem_campos = _versao(sessao)
    a, _ = _maquina(cliente, sessao)
    b, _ = _maquina(cliente, sessao)
    for ag in (a, b):
        _inventario(sessao, ag)
    _criar(cliente, versao, [a.machine_id, b.machine_id])
    _criar(cliente, sem_campos, [a.machine_id])
    base = f"{API}/automations/{versao.automation_id}/configuracao"

    vista = cliente.get(base)
    assert vista.status_code == 200, vista.text
    corpo = vista.json()
    assert corpo["versao"] == {"id": versao.version_id, "versao": "1.0.0"}
    assert [c["chave"] for c in corpo["campos"]] == ["pasta", "limite", "modo", "ativo", "extra"]  # sem a senha
    assert corpo["campos"][0] == {"chave": "pasta", "rotulo": "Pasta da Domínio", "tipo": "pasta", "obrigatorio": True,
                                  "padrao": None, "opcoes": [], "ajuda": "Onde a Domínio grava os arquivos."}
    assert corpo["campos"][2]["opcoes"] == ["rapido", "completo"]
    assert corpo["geral"] == {"valores": {}, "atualizado_em": None, "atualizado_por": None}
    assert {m["maquina_id"]: m["valores"] for m in corpo["maquinas"]} == {a.machine_id: {}, b.machine_id: {}}
    # Versão que declara campo leva a configuração (mesmo vazia); a que não declara, não leva.
    assert _item_do_estado(sessao, a, versao.chave)["configuracao"] == {"valores": {}}
    assert "configuracao" not in _item_do_estado(sessao, a, sem_campos.chave)

    revisao_a, revisao_b = _revisao(sessao, a.machine_id), _revisao(sessao, b.machine_id)
    errado = cliente.put(base, json={"valores": {"pasta": "x" * 4001, "limite": "dez", "modo": "outro",
                                                 "ativo": "talvez", "extra": "{", "nao_existe": 1, "senha": "segredo"}})
    assert errado.status_code == 422, errado.text
    erro = errado.json()["error"]
    assert erro["code"] == "VALIDATION_ERROR"
    assert set(erro["details"]["campos"]) == {"pasta", "limite", "modo", "ativo", "extra", "nao_existe", "senha"}
    assert erro["details"]["campos"]["extra"] == "JSON inválido"
    assert erro["details"]["campos"]["senha"] == "campo não declarado na configuração desta automação"
    assert cliente.put(base, json={"outra_coisa": 1}).status_code == 422
    assert (_revisao(sessao, a.machine_id), _revisao(sessao, b.machine_id)) == (revisao_a, revisao_b)

    gravada = cliente.put(base, json={"valores": {"pasta": "C:\\Dominio\\Arquivos", "limite": "10", "modo": "rapido",
                                                  "ativo": "sim", "extra": '{"lote": 3}'}})
    assert gravada.status_code == 200, gravada.text
    esperado = {"pasta": "C:\\Dominio\\Arquivos", "limite": 10, "modo": "rapido", "ativo": True, "extra": {"lote": 3}}
    assert gravada.json()["geral"]["valores"] == esperado
    assert gravada.json()["geral"]["atualizado_em"] and gravada.json()["geral"]["atualizado_por"]
    assert (_revisao(sessao, a.machine_id), _revisao(sessao, b.machine_id)) == (revisao_a + 1, revisao_b + 1)
    assert _item_do_estado(sessao, b, versao.chave)["configuracao"] == {"valores": esperado}

    # A da máquina vale por cima da geral; valor vazio é "sem valor". Só a máquina afetada ganha revisão.
    da_maquina = cliente.put(f"{base}/maquinas/{a.machine_id}", json={"valores": {"pasta": "D:\\Outra", "limite": None,
                                                                                 "modo": ""}})
    assert da_maquina.status_code == 200, da_maquina.text
    linhas = {m["maquina_id"]: m for m in da_maquina.json()["maquinas"]}
    assert linhas[a.machine_id]["valores"] == {"pasta": "D:\\Outra"} and linhas[a.machine_id]["atualizado_por"]
    assert (_revisao(sessao, a.machine_id), _revisao(sessao, b.machine_id)) == (revisao_a + 2, revisao_b + 1)
    assert _item_do_estado(sessao, a, versao.chave)["configuracao"] == {"valores": {**esperado, "pasta": "D:\\Outra"}}
    assert "configuracao" not in _item_do_estado(sessao, a, sem_campos.chave)

    # Os mesmos valores de novo: nada muda (nem revisão, nem auditoria).
    antes = len(_auditorias(sessao, versao.automation_id))
    assert cliente.put(base, json={"valores": esperado}).status_code == 200
    assert _revisao(sessao, a.machine_id) == revisao_a + 2
    assert len(_auditorias(sessao, versao.automation_id)) == antes

    tirada = cliente.delete(f"{base}/maquinas/{a.machine_id}")
    assert tirada.status_code == 200, tirada.text
    linhas = {m["maquina_id"]: m for m in tirada.json()["maquinas"]}
    assert linhas[a.machine_id]["valores"] == {} and linhas[a.machine_id]["atualizado_em"] is None
    assert _revisao(sessao, a.machine_id) == revisao_a + 3
    assert _item_do_estado(sessao, a, versao.chave)["configuracao"] == {"valores": esperado}
    assert cliente.delete(f"{base}/maquinas/{a.machine_id}").status_code == 200  # de novo: nada a tirar
    assert _revisao(sessao, a.machine_id) == revisao_a + 3

    nao_existe = cliente.put(f"{base}/maquinas/mch_nao_existe", json={"valores": {"pasta": "E:\\"}})
    assert nao_existe.status_code == 404 and nao_existe.json()["error"]["message"] == "Máquina não encontrada."

    # A auditoria guarda só as chaves; nenhum valor.
    auditorias = _auditorias(sessao, versao.automation_id)
    assert [x["escopo"] for x in auditorias] == ["geral", "maquina", "maquina"]
    assert auditorias[0]["chaves"] == ["ativo", "extra", "limite", "modo", "pasta"]
    assert auditorias[1] == {"escopo": "maquina", "maquina_id": a.machine_id, "chaves": ["pasta"]}
    assert auditorias[2] == {"escopo": "maquina", "maquina_id": a.machine_id, "chaves": ["pasta"], "removida": True}
    sessao.expire_all()
    tudo = json.dumps([list(r) for r in sessao.execute(text(
        "SELECT before, after, metadata FROM audit_events WHERE resource_id = :r"), {"r": str(versao.automation_id)})])
    assert "Dominio" not in tudo and "Outra" not in tudo and "lote" not in tudo


def test_configuracao_pede_permissao_e_maquina_com_valores_aparece(cliente, sessao) -> None:
    versao = _versao(sessao)
    _com_configuracao(sessao, versao, [{"chave": "pasta", "rotulo": "Pasta", "tipo": "pasta"}])
    a, _ = _maquina(cliente, sessao)  # sem nenhuma versão da automação
    base = f"{API}/automations/{versao.automation_id}/configuracao"
    assert cliente.get(base).json()["maquinas"] == []
    assert cliente.put(f"{base}/maquinas/{a.machine_id}", json={"valores": {"pasta": "C:\\x"}}).status_code == 200
    maquinas = cliente.get(base).json()["maquinas"]
    assert [(m["maquina_id"], m["valores"]) for m in maquinas] == [(a.machine_id, {"pasta": "C:\\x"})]
    assert cliente.get(f"{API}/automations/999999999/configuracao").status_code == 404

    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cab:
        assert cliente.get(base, headers=cab).status_code == 403
        assert cliente.put(base, json={"valores": {"pasta": "D:\\"}}, headers=cab).status_code == 403
        assert cliente.put(f"{base}/maquinas/{a.machine_id}", json={"valores": {}}, headers=cab).status_code == 403
        assert cliente.delete(f"{base}/maquinas/{a.machine_id}", headers=cab).status_code == 403
    assert cliente.get(base).json()["geral"]["valores"] == {}


def test_configuracao_que_nao_cabe_fica_para_as_versoes_ainda_nao_prontas(sessao) -> None:
    """Com o orçamento do estado desejado apertado, a configuração vai primeiro para a versão que a máquina ainda não
    contou pronta; a ordem dos itens não muda."""
    from modules.fleet.infrastructure import preparos

    pronta = _versao(sessao)
    pendente = _versao(sessao)
    machine_id = novo("mch")
    sessao.execute(text("INSERT INTO machines (id, name) VALUES (:i, :i)"), {"i": machine_id})
    for versao in (pronta, pendente):
        _com_configuracao(sessao, versao, [{"chave": "pasta", "rotulo": "Pasta", "tipo": "pasta"}])
        sessao.execute(text("INSERT INTO configuracoes_de_automacao (automation_id, valores) VALUES (:a, CAST(:v AS jsonb))"),
                       {"a": versao.automation_id, "v": json.dumps({"pasta": "C:\\Trabalho", "sobrou": "fora"})})
        sessao.execute(text("INSERT INTO preparos_de_automacao (machine_id, automation_version_id, python) VALUES (:m, :v, :p)"),
                       {"m": machine_id, "v": versao.version_id, "p": PYTHON})
    sessao.execute(text("INSERT INTO estados_desejados (machine_id, revisao, documento, emitido_em, andamento)"
                        " VALUES (:m, 1, '{}'::jsonb, now(), CAST(:a AS jsonb))"),
                   {"m": machine_id, "a": json.dumps({"revision_target": 1, "items": [
                       {"kind": "automation", "key": pronta.chave, "version": "1.0.0", "state": "ok"}]})})
    sessao.commit()
    automacoes, _ = preparos.itens_desejados(sessao, machine_id)
    # Só o campo que a versão declara (o "sobrou" gravado antes não vai).
    assert [i["configuracao"] for i in automacoes] == [{"valores": {"pasta": "C:\\Trabalho"}}] * 2
    original = preparos.FOLGA_DO_ESTADO_DESEJADO
    try:
        sobra = catalog().message_byte_limit("agent.desired_state") - original
        uso = len(json.dumps([{k: v for k, v in i.items() if k != "configuracao"} for i in automacoes],
                             separators=(",", ":")).encode()) + len(b'[{"key":"python","version":"3.12.10"}]')
        um = len(json.dumps({"configuracao": automacoes[0]["configuracao"]}, ensure_ascii=False,
                            separators=(",", ":")).encode())
        preparos.FOLGA_DO_ESTADO_DESEJADO = original + (sobra - uso - um)  # cabe só uma
        apertado, _ = preparos.itens_desejados(sessao, machine_id)
    finally:
        preparos.FOLGA_DO_ESTADO_DESEJADO = original
    assert {i["key"] for i in apertado if "configuracao" in i} == {pendente.chave}
    assert [i["key"] for i in apertado] == [i["key"] for i in automacoes]


# --------------------------------------------------------------------------- relatório da implantação


def test_relatorio_fica_o_ultimo_e_aparece_na_distribuicao_e_na_maquina(cliente, sessao) -> None:
    versao = _versao(sessao)
    a, _ = _maquina(cliente, sessao)
    fora, _ = _maquina(cliente, sessao)
    _inventario(sessao, a)
    dist_id = _criar(cliente, versao, [a.machine_id])["id"]
    rota = f"{API}/distribuicoes/{dist_id}/maquinas/{a.machine_id}/implantacao"

    sem = cliente.get(rota)
    assert sem.status_code == 404
    assert sem.json()["error"]["message"] == "A máquina ainda não mandou o relatório da implantação."
    assert cliente.get(f"{API}/distribuicoes/{dist_id}/maquinas/{fora.machine_id}/implantacao").status_code == 404
    assert cliente.get(f"{API}/maquinas/{a.machine_id}/implantacoes").json() == []

    revisao = _revisao(sessao, a.machine_id)
    baixando = _relatorio(versao.chave, revisao, "em_andamento", {"diagnostico": "concluida", "download": "em_andamento"},
                          atualizada=timedelta(minutes=-5))
    assert _rotear(sessao, a, "agent.implantacao.relatorio", baixando) == {"guardado": True}
    assert cliente.get(f"{API}/maquinas/{a.machine_id}/implantacoes").json()[0]["etapa_atual"] == "download"

    testes = {"aplicavel": True, "pronto": False, "resumo": "1 reprovado (obrigatório): app.excel_abre.",
              "itens": [{"chave": "app.excel_abre", "nome": "Excel abre", "origem": "automacao", "obrigatorio": True,
                         "situacao": "reprovado", "erro": "O Excel não respondeu em 30 s."}]}
    concluidas = {e: "concluida" for e in ("diagnostico", "download", "integridade", "ambiente", "pre_instalacao",
                                           "dependencias", "configuracao")}
    final = _relatorio(versao.chave, revisao, "reprovada", {**concluidas, "testes": "falhou"}, testes=testes)
    final["etapas"][7]["error_code"] = "READINESS_FAILED"
    assert _rotear(sessao, a, "agent.implantacao.relatorio", final) == {"guardado": True}
    # Atrasado não apaga o mais novo: mesma revisão com data mais velha.
    assert _rotear(sessao, a, "agent.implantacao.relatorio", baixando) == {"guardado": False}

    resposta = cliente.get(rota)
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert set(corpo) == {"situacao", "revisao", "iniciada_em", "atualizada_em", "recebido_em", "etapas", "testes",
                          "configuracao_faltando"}
    assert (corpo["situacao"], corpo["revisao"]) == ("reprovada", revisao)
    explicado = corpo["etapas"][7].pop("erro_explicado")  # Agent 0.5.0: do catálogo de erros
    assert (explicado["codigo"], explicado["quem_resolve"]) == ("READINESS_FAILED", "ti") and explicado["o_que_fazer"]
    assert not any("erro_explicado" in e for e in corpo["etapas"])
    assert corpo["etapas"] == final["etapas"] and corpo["testes"] == testes
    assert corpo["configuracao_faltando"] == [] and corpo["recebido_em"].endswith("Z")

    # Outra revisão (a configuração mudou) com campo faltando substitui a anterior.
    aguardando = _relatorio(versao.chave, revisao + 1, "aguardando_configuracao",
                            {**concluidas, "configuracao": "aguardando"}, atualizada=timedelta(minutes=-20),
                            configuracao_faltando=["pasta"])
    assert _rotear(sessao, a, "agent.implantacao.relatorio", aguardando) == {"guardado": True}
    # Revisão anterior não volta, mesmo com data mais nova.
    velho = copy.deepcopy(final)
    velho.update(atualizada_em=_agora(timedelta(minutes=5)), situacao="disponivel")
    assert _rotear(sessao, a, "agent.implantacao.relatorio", velho) == {"guardado": False}
    corpo = cliente.get(rota).json()
    assert (corpo["situacao"], corpo["revisao"], corpo["configuracao_faltando"]) == (
        "aguardando_configuracao", revisao + 1, ["pasta"])
    lista = cliente.get(f"{API}/maquinas/{a.machine_id}/implantacoes").json()
    assert lista == [{"chave": versao.chave, "versao": "1.0.0", "situacao": "aguardando_configuracao",
                      "etapa_atual": "configuracao", "atualizada_em": aguardando["atualizada_em"]}]
    assert cliente.get(f"{API}/maquinas/mch_nao_existe/implantacoes").status_code == 404

    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cab:
        assert cliente.get(f"{API}/maquinas/{a.machine_id}/implantacoes", headers=cab).status_code == 403
        assert cliente.get(rota, headers=cab).status_code == 403


# --------------------------------------------------------------------------- distribuição


def test_testando_ocupa_vaga_e_aguardando_configuracao_nao(cliente, sessao) -> None:
    _definir_limite(sessao, "distribuicao.simultaneas", 1)
    versao = _versao(sessao)
    _com_configuracao(sessao, versao, [{"chave": "pasta", "rotulo": "Pasta", "tipo": "pasta", "obrigatorio": True}])
    a, _ = _maquina(cliente, sessao)
    b, _ = _maquina(cliente, sessao)
    for ag in (a, b):
        _inventario(sessao, ag)
    dist_id = _criar(cliente, versao, [a.machine_id, b.machine_id])["id"]
    linhas = _por_maquina(_detalhe(cliente, dist_id))
    assert (linhas[a.machine_id]["estado"], linhas[b.machine_id]["estado"]) == ("enviada", "na_fila")
    assert linhas[a.machine_id]["etapa"] is None

    item = {"key": versao.chave, "version": "1.0.0"}
    revisao = _revisao(sessao, a.machine_id)
    _andamento(sessao, a, revisao, [{**item, "state": "preparando", "etapa": "dependencias"}])
    assert _por_maquina(_detalhe(cliente, dist_id))[a.machine_id]["etapa"] == "dependencias"
    # Estado que não muda a linha ainda muda a etapa.
    _andamento(sessao, a, revisao, [{**item, "state": "aplicando", "etapa": "configuracao"}])
    linha = _por_maquina(_detalhe(cliente, dist_id))[a.machine_id]
    assert (linha["estado"], linha["etapa"]) == ("preparando", "configuracao")
    _andamento(sessao, a, revisao, [{**item, "state": "testando", "etapa": "testes"}])
    linhas = _por_maquina(_detalhe(cliente, dist_id))
    assert (linhas[a.machine_id]["estado"], linhas[a.machine_id]["etapa"]) == ("testando", "testes")
    assert linhas[b.machine_id]["estado"] == "na_fila"  # testando ocupa a vaga

    motivos = [{"requisito": "configuracao:pasta", "detalhe": "Campo obrigatório sem valor."}]
    _andamento(sessao, a, revisao, [{**item, "state": "aguardando_configuracao", "etapa": "configuracao",
                                     "motivos": motivos}])
    detalhe = _detalhe(cliente, dist_id)
    linhas = _por_maquina(detalhe)
    assert linhas[a.machine_id]["estado"] == "aguardando_configuracao" and linhas[a.machine_id]["motivos"] == motivos
    assert linhas[a.machine_id]["historico"][-1]["detalhe"] == "Aguardando a configuração: pasta."
    assert linhas[b.machine_id]["estado"] == "enviada"  # aguardando a configuração não ocupa vaga
    assert detalhe["situacao"] == "em_andamento"
    assert detalhe["contagem"] == {"aguardando_configuracao": 1, "enviada": 1}

    # Configurada a pasta, a máquina recebe uma revisão nova e segue.
    gravada = cliente.put(f"{API}/automations/{versao.automation_id}/configuracao",
                          json={"valores": {"pasta": "C:\\Trabalho"}})
    assert gravada.status_code == 200, gravada.text
    nova = _revisao(sessao, a.machine_id)
    assert nova == revisao + 1
    assert _item_do_estado(sessao, a, versao.chave)["configuracao"] == {"valores": {"pasta": "C:\\Trabalho"}}
    _andamento(sessao, a, nova, [{**item, "state": "testando", "etapa": "testes"}])
    _andamento(sessao, a, nova, [{**item, "state": "ok", "etapa": "disponivel"}])
    _andamento(sessao, b, _revisao(sessao, b.machine_id), [{**item, "state": "falhou", "error_code": "READINESS_FAILED",
                                                            "etapa": "testes"}])
    final = _detalhe(cliente, dist_id)
    linhas = _por_maquina(final)
    assert (linhas[a.machine_id]["estado"], linhas[a.machine_id]["etapa"]) == ("pronta", "disponivel")
    assert [h["estado"] for h in linhas[a.machine_id]["historico"]] == [
        "na_fila", "enviada", "preparando", "testando", "aguardando_configuracao", "testando", "pronta"]
    assert linhas[b.machine_id]["estado"] == "falhou" and linhas[b.machine_id]["erro_codigo"] == "READINESS_FAILED"
    assert linhas[b.machine_id]["erro"] == "A versão foi reprovada nos testes de prontidão da máquina (READINESS_FAILED)."
    assert linhas[b.machine_id]["erro_explicado"]["titulo"] == "Um teste de prontidão obrigatório não aprovou."
    assert linhas[a.machine_id]["erro_explicado"] is None
    assert final["situacao"] == "com_problemas"

    # Tentar de novo começa sem etapa.
    assert cliente.post(f"{API}/distribuicoes/{dist_id}/maquinas/{b.machine_id}/tentar-de-novo").status_code == 200
    linha = _por_maquina(_detalhe(cliente, dist_id))[b.machine_id]
    assert linha["estado"] in ("na_fila", "enviada") and linha["etapa"] is None


def test_historico_conta_cada_etapa_e_os_testes_que_reprovaram(cliente, sessao) -> None:
    """O andamento abre a etapa, o relatório a completa; o do fim chega depois de a linha encerrar e ainda entra."""
    versao = _versao(sessao)
    a, _ = _maquina(cliente, sessao)
    _inventario(sessao, a)
    dist_id = _criar(cliente, versao, [a.machine_id])["id"]
    revisao = _revisao(sessao, a.machine_id)
    item = {"key": versao.chave, "version": "1.0.0"}

    def historico() -> list[dict[str, Any]]:
        return _por_maquina(_detalhe(cliente, dist_id))[a.machine_id]["historico"]

    _andamento(sessao, a, revisao, [{**item, "state": "preparando", "etapa": "ambiente"}])
    _andamento(sessao, a, revisao, [{**item, "state": "preparando", "etapa": "dependencias"}])
    assert [(h.get("etapa"), h.get("situacao")) for h in historico()] == [
        (None, None), (None, None), ("ambiente", "concluida"), ("dependencias", "em_andamento")]
    prontas = {e: "concluida" for e in ("ambiente", "dependencias", "configuracao")}
    andando = _relatorio(versao.chave, revisao, "em_andamento", {**prontas, "testes": "em_andamento"},
                         atualizada=timedelta(seconds=-5))
    andando["etapas"][5].update(duracao_ms=41000, detalhe="venv montado com as wheels do pacote")
    _rotear(sessao, a, "agent.implantacao.relatorio", andando)
    linhas = historico()
    assert [h.get("etapa") for h in linhas[2:]] == ["ambiente", "dependencias", "configuracao", "testes"]
    assert (linhas[3]["duracao_ms"], linhas[3]["detalhe"]) == (41000, "venv montado com as wheels do pacote")

    _andamento(sessao, a, revisao, [{**item, "state": "falhou", "error_code": "READINESS_FAILED", "etapa": "testes"}])
    final = _relatorio(versao.chave, revisao, "reprovada", {**prontas, "testes": "falhou"}, testes={
        "aplicavel": True, "pronto": False, "itens": [
            {"chave": "app.excel_abre", "nome": "Excel abre", "origem": "automacao", "obrigatorio": True,
             "situacao": "reprovado", "erro": "O Excel não respondeu em 30 s."}]})
    _rotear(sessao, a, "agent.implantacao.relatorio", final)
    linhas = historico()
    assert [(h["estado"], h.get("situacao")) for h in linhas[-2:]] == [("testando", "falhou"), ("falhou", None)]
    assert linhas[-2]["itens"] == ["Excel abre: O Excel não respondeu em 30 s."]

    # Encerrada há mais tempo que a folga do relatório do fim: não muda mais.
    sessao.execute(text("UPDATE distribuicao_maquinas SET terminado_em = now() - interval '10 minutes'"
                        " WHERE distribuicao_id = :d"), {"d": dist_id})
    sessao.commit()
    depois = _relatorio(versao.chave, revisao, "disponivel", {**prontas, "testes": "concluida", "registro": "concluida"},
                        atualizada=timedelta(seconds=5))
    assert _rotear(sessao, a, "agent.implantacao.relatorio", depois) == {"guardado": True}
    assert historico() == linhas


def test_versao_tirada_da_maquina_aguardando_configuracao_termina(cliente, sessao) -> None:
    """A linha aguardando a configuração não ocupa vaga, mas ainda está na máquina: tirada nos destinos, termina."""
    versao = _versao(sessao)
    _com_configuracao(sessao, versao, [{"chave": "pasta", "rotulo": "Pasta", "tipo": "pasta", "obrigatorio": True}])
    a, _ = _maquina(cliente, sessao)
    _inventario(sessao, a)
    dist_id = _criar(cliente, versao, [a.machine_id])["id"]
    _andamento(sessao, a, _revisao(sessao, a.machine_id), [{
        "key": versao.chave, "version": "1.0.0", "state": "aguardando_configuracao", "etapa": "configuracao",
        "motivos": [{"requisito": "configuracao:pasta", "detalhe": "Sem valor."}]}])
    sessao.execute(text("DELETE FROM preparos_de_automacao WHERE machine_id = :m AND automation_version_id = :v"),
                   {"m": a.machine_id, "v": versao.version_id})
    sessao.commit()
    from modules.fleet.infrastructure.distribuicoes import admitir_na_fila

    admitir_na_fila(sessao)
    linha = _por_maquina(_detalhe(cliente, dist_id))[a.machine_id]
    assert (linha["estado"], linha["erro_codigo"]) == ("falhou", "RETIRADA_DOS_DESTINOS")
