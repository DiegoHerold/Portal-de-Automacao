"""Dados das automações (ADR-071), no PostgreSQL de teste, pela API real e pelo gateway real do Agent.

O Agent é simulado só nas respostas (``agent.dados.andamento``): cada pedido que o Portal manda é conferido contra
``contracts/dados/v1`` e cada andamento passa pelo roteador do gateway, como na conexão de verdade. Os mecanismos do
Agent (rotinas, transferência entre Agents, bloqueio) têm os testes deles em ``agent/tests``.

Cenários: o conjunto nasce da declaração com uma principal; inicializar (adotar) e validar; cópia para a segunda máquina
com identidade própria; transferência da principal com espera dos testes de prontidão e troca; falha no meio com
recuperação (a origem continua principal e desbloqueada); bloqueios da execução (sem principal validada, principal
desconectada, estrutura incompatível, migração pendente, transferência em andamento); uma operação exclusiva por vez; e
nenhum conteúdo de dados no Portal.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

from modules.shared.infrastructure.contracts import validate_document
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_execucao import _rotear
from tests.db.test_distribuicao import (  # noqa: F401 - _cenario_limpo é fixture autouse
    API,
    ESTADO_DESEJADO,
    _agora,
    _andamento,
    _cenario_limpo,
    _criar,
    _inventario,
    _maquina,
    _revisao,
    _ultimo_estado_desejado,
    _versao,
)

PEDIDO = "dados/v1/pedido.schema.json"
ANDAMENTO = "dados/v1/andamento.schema.json"
SHA = "a" * 64
IMPRESSAO = "b" * 64


def _persistencia(sessao, versao, *, estrutura: int = 2, tipo: str = "banco_local") -> None:
    sessao.execute(text(
        "UPDATE automation_versions SET manifest = manifest || CAST(:m AS jsonb) WHERE id = :v"),
        {"v": versao.version_id, "m": json.dumps({
            "schema_version": "1.3", "ambiente": [],
            "persistencia": {"tipo": tipo, "tecnologia": "sqlite", "estrutura": estrutura,
                             "arquivos": ["dados/empresas.db", "dados/progresso.db"],
                             "capacidades": {"backup": True, "restauracao": True, "migracao": True}},
            "manutencao": {r: f"portal_automacoes.dados.padrao:{r}"
                           for r in ("inicializar", "backup", "restaurar", "migrar", "validar")}})})
    sessao.commit()


def _cenario(cliente, sessao, *, estrutura: int = 2) -> tuple[Any, list[Any]]:
    versao = _versao(sessao)
    _persistencia(sessao, versao, estrutura=estrutura)
    maquinas = [_maquina(cliente, sessao)[0] for _ in range(2)]
    for ag in maquinas:
        _inventario(sessao, ag)
    _criar(cliente, versao, [ag.machine_id for ag in maquinas])
    return versao, maquinas


def _dados(cliente, versao) -> dict[str, Any]:
    resposta = cliente.get(f"{API}/automations/{versao.automation_id}/dados")
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _pedidos(sessao, ag) -> list[dict[str, Any]]:
    sessao.expire_all()
    linhas = sessao.execute(text("SELECT payload FROM agent_commands WHERE agent_id = :a AND message_type = "
                                 "'agent.dados.pedido' ORDER BY command_sequence"), {"a": ag.agent_id}).scalars().all()
    for payload in linhas:
        assert validate_document(PEDIDO, payload) is None, payload
    return list(linhas)


def _ultimo_pedido(sessao, ag) -> dict[str, Any]:
    pedidos = _pedidos(sessao, ag)
    assert pedidos, "nenhum pedido para o Agent"
    return pedidos[-1]


def _responder(sessao, ag, pedido: dict[str, Any], estado: str = "concluido", *, codigo: str | None = None,
               **resultado: Any) -> None:
    payload: dict[str, Any] = {"operacao_id": pedido["operacao_id"], "passo": pedido["passo"], "acao": pedido["acao"],
                               "chave": pedido["chave"], "conjunto_id": pedido["conjunto"]["id"], "estado": estado,
                               "etapa": "fim", "em": _agora()}
    if codigo:
        payload["codigo"] = codigo
        payload["detalhe"] = "falhou no teste"
    if resultado:
        payload["resultado"] = resultado
    assert validate_document(ANDAMENTO, payload) is None, payload
    _rotear(sessao, ag, "agent.dados.andamento", payload)


def _arquivo(arquivo_id: str, identidade: str | None = None) -> dict[str, Any]:
    return {"id": arquivo_id, "tamanho": 4096, "sha256": SHA, "estrutura": 2, "identidade": identidade}


def _por_id(maquinas: list[Any], dados: dict[str, Any]) -> tuple[Any, Any]:
    principal_id = dados["conjunto"]["principal"]
    principal = next(ag for ag in maquinas if ag.machine_id == principal_id)
    outra = next(ag for ag in maquinas if ag.machine_id != principal_id)
    return principal, outra


def _operacao(sessao, operacao_id: str) -> dict[str, Any]:
    sessao.expire_all()
    return dict(sessao.execute(text("SELECT estado, codigo, erro, token, passos FROM operacoes_de_dados WHERE id = :i"),
                               {"i": operacao_id}).mappings().one())


def _iniciar(cliente, versao, corpo: dict[str, Any], status: int = 201) -> dict[str, Any]:
    resposta = cliente.post(f"{API}/automations/{versao.automation_id}/dados/operacoes", json=corpo)
    assert resposta.status_code == status, resposta.text
    return resposta.json()


def _inicializar_e_validar(cliente, sessao, versao, principal) -> str:
    operacao = _iniciar(cliente, versao, {"tipo": "inicializar"})
    pedido = _ultimo_pedido(sessao, principal)
    assert pedido["acao"] == "inicializar" and pedido["operacao_id"] == operacao["id"]
    identidade = pedido["conjunto"]["identidade"]
    _responder(sessao, principal, pedido, identidade=identidade, estrutura=2, dados_presentes=True)
    pedido = _ultimo_pedido(sessao, principal)
    assert pedido["acao"] == "validar"
    _responder(sessao, principal, pedido, identidade=identidade, estrutura=2, dados_presentes=True)
    assert _operacao(sessao, operacao["id"])["estado"] == "concluida"
    return identidade


def _executar(cliente, versao) -> Any:
    return cliente.post(f"{API}/fila/execucoes", json={"automation_version_id": versao.version_id, "itens": []})


def test_conjunto_nasce_com_principal_e_vai_no_estado_desejado(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao)
    dados = _dados(cliente, versao)
    assert dados["declaracao"]["tipo"] == "banco_local" and dados["conjunto"]["tecnologia"] == "sqlite"
    principal, outra = _por_id(maquinas, dados)
    papeis = {m["id"]: m["papel"] for m in dados["maquinas"]}
    assert papeis == {principal.machine_id: "principal", outra.machine_id: "copia"}
    assert dados["conjunto"]["compatibilidade"] == "desconhecida"  # ainda não validou
    assert any("ainda não validou" in p for p in dados["pendencias"])

    # O estado desejado de cada máquina leva o item dados (no contrato) e o recurso.
    for ag in maquinas:
        sessao.execute(text("UPDATE estados_desejados SET revisao = revisao WHERE machine_id = :m"), {"m": ag.machine_id})
    from modules.catalog.infrastructure.configuracoes import atualizar_estado_desejado

    atualizar_estado_desejado(sessao, {ag.machine_id for ag in maquinas})
    for ag in maquinas:
        documento = _ultimo_estado_desejado(sessao, ag.agent_id)
        assert validate_document(ESTADO_DESEJADO, documento) is None
        assert "dados" in documento["recursos"]
        item = next(i for i in documento["automations"] if i["key"] == versao.chave)["dados"]
        esperado = "principal" if ag is principal else "copia"
        assert item["papel"] == esperado and item["bloqueio"] is None
        if ag is principal:
            assert item["identidade"] == dados["conjunto"]["identidade"]
        else:
            assert item["identidade"] != dados["conjunto"]["identidade"]  # a cópia nunca é o conjunto oficial

    # Sem a principal validada, a execução é recusada antes de enfileirar, com o motivo.
    recusado = _executar(cliente, versao)
    assert recusado.status_code == 422 and "Dados" in recusado.text


def test_inicializar_validar_e_executar_com_os_dados_certos(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao)
    principal, _ = _por_id(maquinas, _dados(cliente, versao))
    identidade = _inicializar_e_validar(cliente, sessao, versao, principal)
    dados = _dados(cliente, versao)
    assert dados["conjunto"]["estrutura"] == 2 and dados["conjunto"]["compatibilidade"] == "ok"
    linha = next(m for m in dados["maquinas"] if m["id"] == principal.machine_id)
    assert linha["validacao"] == "ok" and linha["identidade_lida"] == identidade
    aceito = _executar(cliente, versao)
    assert aceito.status_code in (200, 201), aceito.text

    # Principal desconectada (e nenhuma outra com os dados): bloqueia dizendo qual.
    sessao.execute(text("UPDATE agents SET connectivity_status = 'offline' WHERE id = :a"), {"a": principal.agent_id})
    sessao.commit()
    bloqueado = _executar(cliente, versao)
    assert bloqueado.status_code == 422 and "desconectada" in bloqueado.text
    sessao.execute(text("UPDATE agents SET connectivity_status = 'online' WHERE id = :a"), {"a": principal.agent_id})
    sessao.commit()

    # Validação que lê outra identidade: a máquina deixa de ter os dados certos.
    _iniciar(cliente, versao, {"tipo": "validar"})
    pedido = _ultimo_pedido(sessao, principal)
    _responder(sessao, principal, pedido, "falhou", codigo="DADOS_IDENTIDADE_DIFERENTE",
               identidade="00000000-0000-4000-8000-000000000000", estrutura=2, dados_presentes=True)
    bloqueado = _executar(cliente, versao)
    assert bloqueado.status_code == 422 and "DADOS_IDENTIDADE_DIFERENTE" in bloqueado.text


def test_copia_para_a_segunda_maquina_tem_identidade_propria(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao)
    principal, destino = _por_id(maquinas, _dados(cliente, versao))
    oficial = _inicializar_e_validar(cliente, sessao, versao, principal)

    operacao = _iniciar(cliente, versao, {"tipo": "copiar", "destino_id": destino.machine_id})
    exportar = _ultimo_pedido(sessao, principal)
    assert exportar["acao"] == "exportar"
    token = exportar["argumentos"]["transferencia"]["token"]
    assert len(token) == 43
    ouvindo = {"enderecos": ["10.0.0.5", "maq-principal"], "porta": 47650, "impressao": IMPRESSAO}

    # Andamento de outra máquina para este passo não vale.
    _responder(sessao, destino, exportar, arquivo=_arquivo("exp1", oficial), ouvindo=ouvindo)
    assert not _pedidos(sessao, destino)

    _responder(sessao, principal, exportar, arquivo=_arquivo("exp1", oficial), ouvindo=ouvindo)
    receber = _ultimo_pedido(sessao, destino)
    assert receber["acao"] == "receber"
    transferencia = receber["argumentos"]["transferencia"]
    assert transferencia["token"] == token and transferencia["impressao"] == IMPRESSAO
    assert transferencia["sha256"] == SHA and transferencia["porta"] == 47650
    _responder(sessao, destino, receber, arquivo=_arquivo("rec1"), retomado_de=0)

    restaurar = _ultimo_pedido(sessao, destino)
    assert restaurar["acao"] == "restaurar" and restaurar["argumentos"]["origem"]["tipo"] == "transferencia"
    nova = restaurar["argumentos"]["nova_identidade"]
    assert nova != oficial and restaurar["conjunto"]["identidade"] == nova
    _responder(sessao, destino, restaurar, identidade=nova, estrutura=2, dados_presentes=True)
    validar = _ultimo_pedido(sessao, destino)
    assert validar["acao"] == "validar" and validar["conjunto"]["identidade"] == nova
    _responder(sessao, destino, validar, identidade=nova, estrutura=2, dados_presentes=True)
    for ag in (principal, destino):
        descartar = _ultimo_pedido(sessao, ag)
        assert descartar["acao"] == "descartar"
        _responder(sessao, ag, descartar)
    final = _operacao(sessao, operacao["id"])
    assert final["estado"] == "concluida" and final["token"] is None  # a autorização some no fim

    dados = _dados(cliente, versao)
    linha = next(m for m in dados["maquinas"] if m["id"] == destino.machine_id)
    assert linha["papel"] == "copia" and linha["identidade"] == nova and linha["validacao"] == "ok"
    assert dados["conjunto"]["identidade"] == oficial and dados["conjunto"]["principal"] == principal.machine_id

    # A cópia guarda os dados, mas não executa: a Fila não a oferece e o Executar nela é recusado (só na principal).
    from modules.dispatch.infrastructure.repositories.sqlalchemy_queue_view import SqlAlchemyQueueReader
    from modules.storage.dados.repositorio import conferir_dados_para_executar

    assert SqlAlchemyQueueReader(sessao).maquinas_sem_os_dados(versao.automation_id, versao.version_id) == frozenset({destino.machine_id})
    recusa = conferir_dados_para_executar(sessao, versao.version_id, destino.machine_id)
    assert recusa and "cópia independente" in recusa and "só na máquina principal" in recusa
    assert conferir_dados_para_executar(sessao, versao.version_id, principal.machine_id) is None
    assert conferir_dados_para_executar(sessao, versao.version_id) is None


def _transferir_ate_o_restaurar(cliente, sessao, versao, principal, destino, oficial) -> dict[str, Any]:
    operacao = _iniciar(cliente, versao, {"tipo": "transferir_principal", "destino_id": destino.machine_id})
    bloquear = _ultimo_pedido(sessao, principal)
    assert bloquear["acao"] == "bloquear" and bloquear["argumentos"]["motivo"] == "transferencia"
    _responder(sessao, principal, bloquear, bloqueio="transferencia")
    # Em transferência: as execuções esperam.
    assert _executar(cliente, versao).status_code == 422
    exportar = _ultimo_pedido(sessao, principal)
    _responder(sessao, principal, exportar, arquivo=_arquivo("exp2", oficial),
               ouvindo={"enderecos": ["10.0.0.5"], "porta": 47650, "impressao": IMPRESSAO})
    return operacao


def test_transferir_a_principal_espera_a_prontidao_e_protege_a_origem(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao)
    origem, destino = _por_id(maquinas, _dados(cliente, versao))
    oficial = _inicializar_e_validar(cliente, sessao, versao, origem)
    operacao = _transferir_ate_o_restaurar(cliente, sessao, versao, origem, destino, oficial)

    receber = _ultimo_pedido(sessao, destino)
    _responder(sessao, destino, receber, arquivo=_arquivo("rec2"), retomado_de=1024)
    restaurar = _ultimo_pedido(sessao, destino)
    assert restaurar["acao"] == "restaurar" and "nova_identidade" not in restaurar["argumentos"]
    assert restaurar["conjunto"]["identidade"] == oficial  # o destino recebe o conjunto oficial
    _responder(sessao, destino, restaurar, identidade=oficial, estrutura=2, dados_presentes=True)
    validar = _ultimo_pedido(sessao, destino)
    _responder(sessao, destino, validar, identidade=oficial, estrutura=2, dados_presentes=True)

    # Agora o Portal espera os testes de prontidão do destino, que já recebeu o conjunto oficial, bloqueado.
    passos = {p["chave"]: p["estado"] for p in _operacao(sessao, operacao["id"])["passos"]}
    assert passos["prontidao"] == "em_andamento" and passos["trocar"] == "pendente"
    documento = _ultimo_estado_desejado(sessao, destino.agent_id)
    item = next(i for i in documento["automations"] if i["key"] == versao.chave)["dados"]
    assert item["identidade"] == oficial and item["bloqueio"] == "transferencia"

    _andamento(sessao, destino, _revisao(sessao, destino.machine_id),
               [{"key": versao.chave, "version": "1.0.0", "state": "ok"}])
    passos = {p["chave"]: p["estado"] for p in _operacao(sessao, operacao["id"])["passos"]}
    assert passos["prontidao"] == "concluido" and passos["trocar"] == "concluido"
    proteger = _ultimo_pedido(sessao, origem)
    assert proteger["acao"] == "bloquear" and proteger["argumentos"]["motivo"] == "transferido"
    _responder(sessao, origem, proteger, bloqueio="transferido")
    for ag in (origem, destino):
        descartar = _ultimo_pedido(sessao, ag)
        assert descartar["acao"] == "descartar"
        _responder(sessao, ag, descartar)
    assert _operacao(sessao, operacao["id"])["estado"] == "concluida"

    dados = _dados(cliente, versao)
    papeis = {m["id"]: (m["papel"], m["bloqueio"]) for m in dados["maquinas"]}
    assert papeis[destino.machine_id] == ("principal", None)
    assert papeis[origem.machine_id] == ("antiga_principal", "transferido")  # nada apagado, protegida
    assert dados["conjunto"]["principal"] == destino.machine_id and dados["conjunto"]["identidade"] == oficial
    documento = _ultimo_estado_desejado(sessao, origem.agent_id)
    item = next(i for i in documento["automations"] if i["key"] == versao.chave)["dados"]
    assert item["papel"] == "antiga_principal" and item["bloqueio"] == "transferido"
    auditoria = sessao.execute(text("SELECT count(*) FROM audit_events WHERE action = 'dados.transferir_principal' "
                                    "AND resource_id = :c"), {"c": dados["conjunto"]["id"]}).scalar_one()
    assert auditoria == 1

    # A Fila não oferece mais à antiga principal (o Agent dela recusaria com DADOS_BLOQUEADOS e o job voltaria a ela).
    from modules.dispatch.infrastructure.repositories.sqlalchemy_queue_view import SqlAlchemyQueueReader

    assert SqlAlchemyQueueReader(sessao).maquinas_sem_os_dados(versao.automation_id, versao.version_id) == frozenset({origem.machine_id})


def test_versao_que_deixa_de_guardar_dados_roda_em_qualquer_maquina(cliente, sessao) -> None:
    """21/12/2026: a segunda máquina ficou como cópia e, mesmo sem persistência na versão nova, a Fila não a oferecia."""
    from modules.dispatch.infrastructure.repositories.sqlalchemy_queue_view import SqlAlchemyQueueReader
    from modules.storage.dados.repositorio import conferir_dados_para_executar

    versao, maquinas = _cenario(cliente, sessao)
    copia = next(m["id"] for m in _dados(cliente, versao)["maquinas"] if m["papel"] == "copia")
    fila = SqlAlchemyQueueReader(sessao)
    assert fila.maquinas_sem_os_dados(versao.automation_id, versao.version_id) == frozenset({copia})
    sessao.execute(text("UPDATE automation_versions SET manifest = manifest || '{\"persistencia\": {\"tipo\": \"nenhuma\"}}'"
                        " WHERE id = :v"), {"v": versao.version_id})
    sessao.commit()
    assert fila.maquinas_sem_os_dados(versao.automation_id, versao.version_id) == frozenset()
    assert all(conferir_dados_para_executar(sessao, versao.version_id, ag.machine_id) is None for ag in maquinas)


def test_transferencia_interrompida_recupera_e_a_origem_continua_principal(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao)
    origem, destino = _por_id(maquinas, _dados(cliente, versao))
    oficial = _inicializar_e_validar(cliente, sessao, versao, origem)
    operacao = _transferir_ate_o_restaurar(cliente, sessao, versao, origem, destino, oficial)

    receber = _ultimo_pedido(sessao, destino)
    _responder(sessao, destino, receber, "falhou", codigo="DADOS_TRANSFERENCIA_FALHOU")
    # Recuperação: desbloquear a origem, descartar no destino e na origem.
    desbloquear = _ultimo_pedido(sessao, origem)
    assert desbloquear["acao"] == "desbloquear"
    _responder(sessao, origem, desbloquear, bloqueio=None)
    descartar = _ultimo_pedido(sessao, destino)
    assert descartar["acao"] == "descartar"
    _responder(sessao, destino, descartar)
    descartar = _ultimo_pedido(sessao, origem)
    assert descartar["acao"] == "descartar"
    _responder(sessao, origem, descartar)

    final = _operacao(sessao, operacao["id"])
    assert final["estado"] == "recuperada" and final["codigo"] == "DADOS_TRANSFERENCIA_FALHOU"
    assert final["token"] is None
    dados = _dados(cliente, versao)
    papeis = {m["id"]: (m["papel"], m["bloqueio"]) for m in dados["maquinas"]}
    assert papeis[origem.machine_id] == ("principal", None)
    assert papeis[destino.machine_id][0] == "copia"
    assert _executar(cliente, versao).status_code in (200, 201)  # volta a executar na principal


def test_estrutura_migracao_exclusiva_e_incompativel(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao, estrutura=2)
    principal, destino = _por_id(maquinas, _dados(cliente, versao))
    _inicializar_e_validar(cliente, sessao, versao, principal)

    # Versão nova espera a estrutura 3: execução bloqueada até migrar.
    _persistencia(sessao, versao, estrutura=3)
    bloqueado = _executar(cliente, versao)
    assert bloqueado.status_code == 422 and "migração" in bloqueado.text
    assert any("rode a migração" in p for p in _dados(cliente, versao)["pendencias"])

    operacao = _iniciar(cliente, versao, {"tipo": "migrar"})
    # Uma operação que mexe nos dados por vez.
    outra = cliente.post(f"{API}/automations/{versao.automation_id}/dados/operacoes",
                         json={"tipo": "copiar", "destino_id": destino.machine_id})
    assert outra.status_code == 409 and "em andamento" in outra.text
    bloquear = _ultimo_pedido(sessao, principal)
    assert bloquear["argumentos"]["motivo"] == "migracao"
    _responder(sessao, principal, bloquear, bloqueio="migracao")
    migrar = _ultimo_pedido(sessao, principal)
    assert migrar["acao"] == "migrar" and migrar["argumentos"]["estrutura_alvo"] == 3
    _responder(sessao, principal, migrar, estrutura=3, protecao=_arquivo("prot1"))
    validar = _ultimo_pedido(sessao, principal)
    _responder(sessao, principal, validar, identidade=validar["conjunto"]["identidade"], estrutura=3,
               dados_presentes=True)
    desbloquear = _ultimo_pedido(sessao, principal)
    _responder(sessao, principal, desbloquear, bloqueio=None)
    assert _operacao(sessao, operacao["id"])["estado"] == "concluida"
    dados = _dados(cliente, versao)
    assert dados["conjunto"]["estrutura"] == 3 and dados["conjunto"]["compatibilidade"] == "ok"
    assert [b["tipo"] for b in dados["backups"]] == ["protecao"]  # a proteção antes de migrar ficou registrada
    assert _executar(cliente, versao).status_code in (200, 201)

    # A versão antiga (estrutura 2) não roda mais sobre os dados na 3.
    _persistencia(sessao, versao, estrutura=2)
    bloqueado = _executar(cliente, versao)
    assert bloqueado.status_code == 422 and "voltar a versão não volta a estrutura" in bloqueado.text


def test_backup_e_teste_de_restauracao_registram_so_o_administrativo(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao)
    principal, _ = _por_id(maquinas, _dados(cliente, versao))
    _inicializar_e_validar(cliente, sessao, versao, principal)
    operacao = _iniciar(cliente, versao, {"tipo": "backup", "testar": True})
    backup = _ultimo_pedido(sessao, principal)
    assert backup["acao"] == "backup"
    _responder(sessao, principal, backup, arquivo={**_arquivo("bkp-1"), "local": "C:\\ProgramData\\x\\bkp-1.zip"})
    testar = _ultimo_pedido(sessao, principal)
    assert testar["acao"] == "testar_backup" and testar["argumentos"]["origem"] == {
        "tipo": "backup", "id": "bkp-1", "sha256": SHA}
    _responder(sessao, principal, testar, verificacoes=[{"nome": "restaurou numa pasta à parte", "ok": True}])
    assert _operacao(sessao, operacao["id"])["estado"] == "concluida"
    registro = _dados(cliente, versao)["backups"][0]
    assert registro["validacao"] == "ok" and registro["sha256"] == SHA and registro["tamanho"] == 4096
    assert registro["local"].endswith("bkp-1.zip")

    # Restaurar sobre dados que existem exige substituir, e o Portal faz a proteção antes.
    sem = cliente.post(f"{API}/automations/{versao.automation_id}/dados/operacoes",
                       json={"tipo": "restaurar", "backup_id": registro["id"]})
    assert sem.status_code == 422 and "substituir" in sem.text
    com = _iniciar(cliente, versao, {"tipo": "restaurar", "backup_id": registro["id"], "substituir": True})
    protecao = _ultimo_pedido(sessao, principal)
    assert protecao["acao"] == "backup" and com["passos"][0]["chave"] == "protecao"

    # Importar um dump: só o caminho na máquina (ou na rede) vai ao Agent, nunca o arquivo ao Portal.
    invalido = cliente.post(f"{API}/automations/{versao.automation_id}/dados/operacoes",
                            json={"tipo": "importar", "caminho": "../../etc/passwd", "substituir": True})
    assert invalido.status_code == 409 or invalido.status_code == 422

    # Nenhuma coluna das tabelas de dados guarda conteúdo binário.
    binarias = sessao.execute(text(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_name IN "
        "('conjuntos_de_dados', 'maquinas_do_conjunto', 'operacoes_de_dados', 'backups_de_dados') "
        "AND data_type IN ('bytea', 'oid')")).all()
    assert binarias == []


def test_papel_e_pessoa_sem_permissao(cliente, sessao) -> None:
    versao, maquinas = _cenario(cliente, sessao)
    principal, outra = _por_id(maquinas, _dados(cliente, versao))
    base = f"{API}/automations/{versao.automation_id}/dados/maquinas"
    # Banco local: outra máquina não usa o banco da principal pela rede.
    recusado = cliente.put(f"{base}/{outra.machine_id}", json={"papel": "usa_principal"})
    assert recusado.status_code == 422 and "própria máquina" in recusado.text
    # Já há principal: trocar só por transferência.
    recusado = cliente.put(f"{base}/{outra.machine_id}", json={"papel": "principal"})
    assert recusado.status_code == 409
    sem_persistencia = _versao(sessao)
    resposta = cliente.get(f"{API}/automations/{sem_persistencia.automation_id}/dados")
    assert resposta.status_code == 200 and resposta.json()["conjunto"] is None


def test_preparacao_escolhida_antes_comeca_quando_a_versao_chega_e_nunca_numa_atualizacao(cliente, sessao) -> None:
    """ADR-073: no assistente, antes de a versão ir às máquinas, a pessoa escolhe quem fica com os dados e como
    prepará-los (aqui, importar um dump que está na máquina). A escolhida vira a principal mesmo chegando junto com
    outra; a importação começa sozinha quando a versão fica instalada lá e a escolha some. Com os dados já preparados
    (uma atualização), nada é restaurado sozinho."""
    versao = _versao(sessao)
    _persistencia(sessao, versao)
    maquinas = [_maquina(cliente, sessao)[0] for _ in range(2)]
    for ag in maquinas:
        _inventario(sessao, ag)
    escolhida = max(maquinas, key=lambda ag: ag.machine_id)  # a que não seria a principal pela ordem
    outra = next(ag for ag in maquinas if ag is not escolhida)
    base = f"{API}/automations/{versao.automation_id}/dados"

    assert {c["id"] for c in _dados(cliente, versao)["candidatas"]} >= {ag.machine_id for ag in maquinas}
    recusada = cliente.put(f"{base}/preparacao", json={"maquina_id": escolhida.machine_id, "tipo": "importar",
                                                       "caminho": "relativo/dump.db"})
    assert recusada.status_code == 422, recusada.text
    caminho = "C:\\dumps\\folha-2026-12.db"
    escolha = cliente.put(f"{base}/preparacao", json={"maquina_id": escolhida.machine_id, "tipo": "importar",
                                                      "caminho": caminho})
    assert escolha.status_code == 200, escolha.text
    assert escolha.json()["preparacao"]["maquina_id"] == escolhida.machine_id
    assert escolha.json()["preparacao"]["caminho"] == caminho and escolha.json()["maquinas"] == []
    assert not _pedidos(sessao, escolhida)

    _criar(cliente, versao, [ag.machine_id for ag in maquinas])
    dados = _dados(cliente, versao)
    assert dados["conjunto"]["principal"] == escolhida.machine_id
    assert not _pedidos(sessao, escolhida)  # ainda não instalada: espera
    # A versão chegou e parou na configuração esperando os dados: a importação começa.
    _andamento(sessao, escolhida, _revisao(sessao, escolhida.machine_id),
               [{"key": versao.chave, "version": "1.0.0", "state": "aguardando_configuracao", "etapa": "configuracao",
                 "motivos": [{"requisito": "dados:sem_dados", "detalhe": "a pasta de dados está vazia"}]}])
    # Importar pela etapa Dados é substituir: antes, a proteção "se houver dados"; a máquina vazia a pula.
    protecao = _ultimo_pedido(sessao, escolhida)
    assert protecao["acao"] == "backup" and "se_houver_dados" not in protecao.get("argumentos", {})
    _responder(sessao, escolhida, protecao, "recusado", codigo="DADOS_SEM_DADOS")
    restaurar = _ultimo_pedido(sessao, escolhida)
    assert restaurar["acao"] == "restaurar" and restaurar["argumentos"]["substituir"] is True
    assert restaurar["argumentos"]["origem"] == {"tipo": "caminho", "caminho": caminho}
    assert not _pedidos(sessao, outra)
    dados = _dados(cliente, versao)
    assert dados["preparacao"] is None
    operacao = next(o for o in dados["operacoes"] if o["tipo"] == "importar")
    assert operacao["automatica"] is True
    identidade = restaurar["conjunto"]["identidade"]
    _responder(sessao, escolhida, restaurar, identidade=identidade, estrutura=2, dados_presentes=True)
    validar = _ultimo_pedido(sessao, escolhida)
    assert validar["acao"] == "validar"
    _responder(sessao, escolhida, validar, identidade=identidade, estrutura=2, dados_presentes=True)
    assert _operacao(sessao, operacao["id"])["estado"] == "concluida"

    # Atualização: a escolha de novo é recusada; outro andamento não pede nada.
    pedidos_antes = len(_pedidos(sessao, escolhida))
    de_novo = cliente.put(f"{base}/preparacao", json={"maquina_id": escolhida.machine_id, "tipo": "inicializar"})
    assert de_novo.status_code == 409 and "nada é restaurado sozinho" in de_novo.text
    _andamento(sessao, escolhida, _revisao(sessao, escolhida.machine_id),
               [{"key": versao.chave, "version": "1.0.0", "state": "ok"}])
    assert len(_pedidos(sessao, escolhida)) == pedidos_antes
    auditoria = sessao.execute(text("SELECT count(*) FROM audit_events WHERE action = 'dados.preparacao'")).scalar_one()
    assert auditoria >= 1


def test_preparacao_recusada_pelo_que_ja_existe_fica_com_o_motivo(cliente, sessao) -> None:
    """A importação sobre dados que já estão na máquina não roda sozinha (pediria substituir): a escolha guarda o
    motivo para a tela, sem repetir a cada andamento."""
    versao, maquinas = _cenario(cliente, sessao)
    principal, _ = _por_id(maquinas, _dados(cliente, versao))
    sessao.execute(text("UPDATE maquinas_do_conjunto SET dados_presentes = true WHERE machine_id = :m"),
                   {"m": principal.machine_id})
    sessao.commit()
    base = f"{API}/automations/{versao.automation_id}/dados"
    escolha = cliente.put(f"{base}/preparacao", json={"maquina_id": principal.machine_id, "tipo": "importar",
                                                      "caminho": "C:\\dumps\\x.db"})
    assert escolha.status_code == 409 and "DADOS_JA_PREPARADOS" in escolha.text
    sessao.execute(text("UPDATE maquinas_do_conjunto SET dados_presentes = false WHERE machine_id = :m"),
                   {"m": principal.machine_id})
    sessao.commit()
    assert cliente.put(f"{base}/preparacao", json={"maquina_id": principal.machine_id, "tipo": "importar",
                                                   "caminho": "C:\\dumps\\x.db"}).status_code == 200
    assert cliente.delete(f"{base}/preparacao").json()["preparacao"] is None


def test_preparacao_mostra_por_que_espera_e_comeca_quando_a_outra_operacao_termina(cliente, sessao) -> None:
    """A escolha que não começou diz o motivo real (aqui: a versão não chegou, depois outra operação aberta). Quando
    a operação que a segurava termina, a importação começa sem outro aviso da máquina; "Tentar agora" apaga uma recusa
    guardada e confere de novo."""
    versao, maquinas = _cenario(cliente, sessao)
    principal, _ = _por_id(maquinas, _dados(cliente, versao))
    base = f"{API}/automations/{versao.automation_id}/dados"
    assert cliente.post(f"{base}/preparacao/tentar").status_code == 404

    escolha = cliente.put(f"{base}/preparacao", json={"maquina_id": principal.machine_id, "tipo": "importar",
                                                      "caminho": "C:\\dumps\\x.db"})
    assert escolha.status_code == 200, escolha.text
    assert "informar a instalação da versão 1.0.0" in escolha.json()["preparacao"]["espera"]
    assert escolha.json()["preparacao"]["espera_codigo"] == "instalando"
    candidata = next(c for c in escolha.json()["candidatas"] if c["id"] == principal.machine_id)
    assert (candidata["versao"], candidata["pronta_para_dados"]) == ("1.0.0", False)  # a versão ainda não chegou lá

    operacao = _iniciar(cliente, versao, {"tipo": "inicializar"})  # a pessoa começou outra coisa antes
    inicializar = _ultimo_pedido(sessao, principal)
    _andamento(sessao, principal, _revisao(sessao, principal.machine_id),
               [{"key": versao.chave, "version": "1.0.0", "state": "aguardando_configuracao", "etapa": "configuracao",
                 "motivos": [{"requisito": "dados:sem_dados", "detalhe": "a pasta de dados está vazia"}]}])
    assert _ultimo_pedido(sessao, principal)["passo"] == inicializar["passo"]  # segurada pela operação aberta
    vista = _dados(cliente, versao)
    espera = vista["preparacao"]["espera"]
    assert "Outra operação nos dados está em andamento (inicializar)" in espera and "cancele na aba Dados" in espera
    assert vista["preparacao"]["espera_codigo"] == "outra_operacao"
    assert next(c for c in vista["candidatas"] if c["id"] == principal.machine_id)["pronta_para_dados"] is True

    _responder(sessao, principal, inicializar, "falhou", codigo="DADOS_ROTINA_FALHOU")
    assert _operacao(sessao, operacao["id"])["estado"] == "falhou"
    protecao = _ultimo_pedido(sessao, principal)
    assert protecao["acao"] == "backup" and protecao["operacao_id"] != operacao["id"]
    assert _dados(cliente, versao)["preparacao"] is None

    # Recusa guardada: "Tentar agora" apaga e confere de novo (aqui, a importação já em andamento segura outra vez).
    sessao.execute(text("UPDATE conjuntos_de_dados SET preparacao = CAST(:p AS jsonb) WHERE automation_id = :a"),
                   {"a": versao.automation_id, "p": json.dumps({"maquina_id": principal.machine_id, "tipo": "importar",
                                                                "caminho": "C:\\dumps\\x.db", "erro": "antiga"})})
    sessao.commit()
    tentada = cliente.post(f"{base}/preparacao/tentar")
    assert tentada.status_code == 200, tentada.text
    assert "erro" not in tentada.json()["preparacao"] and "Outra operação" in tentada.json()["preparacao"]["espera"]


def test_preparacao_parada_por_desconexao_recomeca_sozinha_e_executar_espera_os_dados(cliente, sessao) -> None:
    """16/12/2026: a máquina caiu bem na hora da escolha. A tela diz por que não começou (não "Começando"), executar
    é recusado dizendo que os dados ainda não chegaram, e a retomada periódica começa a importação quando ela volta,
    sem esperar outro aviso da máquina."""
    from modules.storage.dados.repositorio import retomar_preparacoes

    versao, maquinas = _cenario(cliente, sessao)
    principal, _ = _por_id(maquinas, _dados(cliente, versao))
    base = f"{API}/automations/{versao.automation_id}/dados"
    _andamento(sessao, principal, _revisao(sessao, principal.machine_id),
               [{"key": versao.chave, "version": "1.0.0", "state": "aguardando_configuracao", "etapa": "configuracao",
                 "motivos": [{"requisito": "dados:sem_dados", "detalhe": "a pasta de dados está vazia"}]}])
    sessao.execute(text("UPDATE agents SET connectivity_status = 'offline' WHERE id = :a"), {"a": principal.agent_id})
    sessao.commit()
    escolha = cliente.put(f"{base}/preparacao", json={"maquina_id": principal.machine_id, "tipo": "importar",
                                                      "caminho": "C:\\dumps\\x.db"})
    assert escolha.status_code == 200, escolha.text
    assert escolha.json()["preparacao"]["espera_codigo"] == "desconectada"
    assert "aguardando" not in escolha.json()["preparacao"]  # o registro interno não vai para a tela

    recusa = _executar(cliente, versao)
    assert recusa.status_code == 422 and "Os dados ainda não chegaram: a importação dos dados" in recusa.text

    # Voltou: nada a segura agora, mas a última tentativa foi recusada; a tela diz isso e que o Portal tenta de novo.
    sessao.execute(text("UPDATE agents SET connectivity_status = 'online' WHERE id = :a"), {"a": principal.agent_id})
    sessao.commit()
    vista = _dados(cliente, versao)["preparacao"]
    assert vista["espera_codigo"] == "desconectada" and "tenta de novo em até 30 s" in vista["espera"]

    assert retomar_preparacoes(sessao) == 1
    depois = _dados(cliente, versao)
    assert depois["preparacao"] is None
    assert any(o["tipo"] == "importar" and o["estado"] == "em_andamento" and o["automatica"] for o in depois["operacoes"])


def test_dump_enviado_pela_tela_vai_cifrado_ao_agent_e_some_depois_do_restaurar(cliente, sessao) -> None:
    """ADR-075: a pessoa escolhe ou arrasta o dump na etapa Dados. Ele sobe em partes (retoma de onde parou), fica
    cifrado no Portal, vira a origem ``envio`` do restaurar, só o Agent da máquina da operação baixa (o conteúdo
    decifrado, igual ao enviado) e o Portal apaga o arquivo quando a operação termina. Vencido sem uso, a limpeza apaga."""
    import hashlib
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from infrastructure.config import get_settings
    from modules.storage.dados.envios import montar_envios

    versao = _versao(sessao)
    _persistencia(sessao, versao)
    ag, token = _maquina(cliente, sessao)
    outro, token_do_outro = _maquina(cliente, sessao)
    for maquina in (ag, outro):
        _inventario(sessao, maquina)
    base = f"{API}/automations/{versao.automation_id}/dados"
    conteudo = b"SQLite format 3\x00" + bytes(range(256)) * 300
    meio = 40_000

    def parte(envio_id: str, inicio: int, dados: bytes) -> Any:
        return cliente.put(f"{base}/envios/{envio_id}?inicio={inicio}", content=dados,
                           headers={"Content-Type": "application/octet-stream"})

    criado = cliente.post(f"{base}/envios", json={"nome": "C:\\dumps\\folha.db", "tamanho": len(conteudo)})
    assert criado.status_code == 201, criado.text
    envio_id = criado.json()["id"]
    assert criado.json()["nome"] == "folha.db" and criado.json()["recebido"] == 0
    assert parte(envio_id, 0, conteudo[:meio]).json()["recebido"] == meio
    fora = parte(envio_id, 0, conteudo[:10])
    assert fora.status_code == 409 and fora.json()["recebido"] == meio  # a tela retoma dali
    incompleto = cliente.put(f"{base}/preparacao", json={"maquina_id": ag.machine_id, "tipo": "importar",
                                                         "envio_id": envio_id})
    assert incompleto.status_code == 409 and "100%" in incompleto.text
    assert parte(envio_id, meio, conteudo[meio:]).json()["recebido"] == len(conteudo)
    concluido = cliente.post(f"{base}/envios/{envio_id}/concluir")
    assert concluido.status_code == 200, concluido.text
    assert concluido.json()["sha256"] == hashlib.sha256(conteudo).hexdigest() and concluido.json()["concluido"]
    guardado = Path(get_settings().pasta_dos_envios_de_dados) / f"{envio_id}.bin"
    bruto = guardado.read_bytes()
    assert b"SQLite format 3" not in bruto and bytes(range(256)) not in bruto  # cifrado no disco

    escolha = cliente.put(f"{base}/preparacao", json={"maquina_id": ag.machine_id, "tipo": "importar",
                                                      "envio_id": envio_id})
    assert escolha.status_code == 200, escolha.text
    assert escolha.json()["preparacao"]["envio_nome"] == "folha.db"
    _criar(cliente, versao, [ag.machine_id])
    _andamento(sessao, ag, _revisao(sessao, ag.machine_id),
               [{"key": versao.chave, "version": "1.0.0", "state": "aguardando_configuracao", "etapa": "configuracao",
                 "motivos": [{"requisito": "dados:sem_dados", "detalhe": "a pasta de dados está vazia"}]}])
    # A máquina já tinha dados (de uma tentativa anterior) que o Portal não sabia: a proteção roda e o restaurar substitui.
    protecao = _ultimo_pedido(sessao, ag)
    assert protecao["acao"] == "backup"
    _responder(sessao, ag, protecao, arquivo=_arquivo("bkp_protecao"), identidade=protecao["conjunto"]["identidade"],
               estrutura=2, dados_presentes=True)
    restaurar = _ultimo_pedido(sessao, ag)  # conferido contra contracts/dados/v1
    assert restaurar["acao"] == "restaurar" and restaurar["argumentos"]["substituir"] is True
    assert restaurar["argumentos"]["origem"] == {"tipo": "envio", "id": envio_id, "sha256": hashlib.sha256(conteudo).hexdigest(),
                                                  "tamanho": len(conteudo), "nome": "folha.db"}

    url = f"{API}/agent-gateway/dados/operacoes/{restaurar['operacao_id']}/envio"
    assert cliente.get(url, headers={"Authorization": f"Bearer {token_do_outro}"}).status_code == 404  # outra máquina
    baixado = cliente.get(url, headers={"Authorization": f"Bearer {token}"})
    assert baixado.status_code == 200 and baixado.content == conteudo

    identidade = restaurar["conjunto"]["identidade"]
    _responder(sessao, ag, restaurar, identidade=identidade, estrutura=2, dados_presentes=True)
    validar = _ultimo_pedido(sessao, ag)
    assert validar["acao"] == "validar"
    _responder(sessao, ag, validar, identidade=identidade, estrutura=2, dados_presentes=True)
    assert not guardado.exists()  # restaurado: o Portal apagou
    sessao.expire_all()
    assert sessao.execute(text("SELECT apagado_em IS NOT NULL FROM dados_envios WHERE id = :i"), {"i": envio_id}).scalar_one()
    assert cliente.get(url, headers={"Authorization": f"Bearer {token}"}).status_code == 404

    # Outro envio, concluído e esquecido: vencido, a limpeza apaga.
    esquecido = cliente.post(f"{base}/envios", json={"nome": "velho.db", "tamanho": 5}).json()["id"]
    assert parte(esquecido, 0, b"12345").status_code == 200
    cliente.post(f"{base}/envios/{esquecido}/concluir")
    sessao.execute(text("UPDATE dados_envios SET expira_em = :t WHERE id = :i"),
                   {"t": datetime.now(UTC) - timedelta(minutes=1), "i": esquecido})
    sessao.commit()
    assert montar_envios(sessao).limpar() == 1
    sessao.commit()
    assert not (Path(get_settings().pasta_dos_envios_de_dados) / f"{esquecido}.bin").exists()


def test_dump_escolhido_poe_as_empresas_do_empresas_db_no_cadastro_do_portal_na_hora(cliente, sessao, tmp_path) -> None:
    """ADR-078 (muda o ADR-076): o dump enviado pela tela (um .zip com os bancos) leva as empresas do empresas.db para o
    cadastro de itens do Portal já na escolha, sem esperar a máquina; a restauração depois mostra o mesmo resultado e
    não importa de novo."""
    import io
    import zipfile

    from tests.db.test_fase5_painel_itens import _empresas_db

    versao = _versao(sessao)
    _persistencia(sessao, versao)
    sessao.execute(text("UPDATE automation_versions SET manifest = manifest || CAST(:m AS jsonb) WHERE id = :v"),
                   {"v": versao.version_id, "m": json.dumps({"items": {
                       "key": "codigo", "label": "Empresa", "group_attribute": "matriz_codigo"}})})
    sessao.commit()
    ag, _ = _maquina(cliente, sessao)
    _inventario(sessao, ag)
    base = f"{API}/automations/{versao.automation_id}/dados"
    pacote = io.BytesIO()
    with zipfile.ZipFile(pacote, "w", zipfile.ZIP_STORED) as z:
        z.writestr("dados/empresas.db", _empresas_db(tmp_path))
        z.writestr("dados/progresso.db", b"SQLite format 3\x00")
    conteudo = pacote.getvalue()
    envio_id = cliente.post(f"{base}/envios", json={"nome": "dados.zip", "tamanho": len(conteudo)}).json()["id"]
    assert cliente.put(f"{base}/envios/{envio_id}?inicio=0", content=conteudo,
                       headers={"Content-Type": "application/octet-stream"}).status_code == 200
    assert cliente.post(f"{base}/envios/{envio_id}/concluir").status_code == 200
    escolha = cliente.put(f"{base}/preparacao", json={"maquina_id": ag.machine_id, "tipo": "importar",
                                                      "envio_id": envio_id})
    assert escolha.status_code == 200, escolha.text
    assert escolha.json()["preparacao"]["cadastro"] == {"criados": 3, "alterados": 0, "iguais": 0}
    itens = f"{API}/automations/{versao.automation_id}/itens"
    assert {i["chave"] for i in cliente.get(itens).json()["itens"]} == {"5081", "5076", "5066"}  # já, sem a máquina
    _criar(cliente, versao, [ag.machine_id])
    _andamento(sessao, ag, _revisao(sessao, ag.machine_id),
               [{"key": versao.chave, "version": "1.0.0", "state": "aguardando_configuracao", "etapa": "configuracao",
                 "motivos": [{"requisito": "dados:sem_dados", "detalhe": "a pasta de dados está vazia"}]}])
    _responder(sessao, ag, _ultimo_pedido(sessao, ag), "recusado", codigo="DADOS_SEM_DADOS")  # proteção: nada a proteger
    restaurar = _ultimo_pedido(sessao, ag)
    assert restaurar["acao"] == "restaurar"
    identidade = restaurar["conjunto"]["identidade"]
    _responder(sessao, ag, restaurar, identidade=identidade, estrutura=2, dados_presentes=True)
    _responder(sessao, ag, _ultimo_pedido(sessao, ag), identidade=identidade, estrutura=2, dados_presentes=True)

    operacao = next(o for o in _dados(cliente, versao)["operacoes"] if o["tipo"] == "importar")
    assert operacao["estado"] == "concluida" and operacao["envio"] is True
    assert operacao["cadastro"] == {"criados": 3, "alterados": 0, "iguais": 0}
    lista = cliente.get(itens).json()
    assert {i["chave"] for i in lista["itens"]} == {"5081", "5076", "5066"}
    assert sessao.execute(text("SELECT count(*) FROM audit_events WHERE action = 'automacao.item.importado' "
                               "AND resource_id LIKE :r"), {"r": f"{versao.automation_id}:%"}).scalar_one() == 3


def test_dump_com_o_banco_de_outra_automacao_segue_as_colunas_do_item_dela(cliente, sessao, tmp_path) -> None:
    """O empresas.db do DET (cnpj, razao_social, ativo) não tem o código da Integração Contábil."""
    import sqlite3

    arquivo = tmp_path / "empresas.db"
    con = sqlite3.connect(arquivo)
    con.execute("CREATE TABLE empresas (id INTEGER PRIMARY KEY, cnpj TEXT, razao_social TEXT, ativo INTEGER)")
    con.execute("INSERT INTO empresas VALUES (1, '00123456000101', 'Padaria Sol', 1), (2, '00123456000202', 'Oficina', 0)")
    con.commit()
    con.close()
    versao = _versao(sessao)
    _persistencia(sessao, versao)
    sessao.execute(text("UPDATE automation_versions SET manifest = manifest || CAST(:m AS jsonb) WHERE id = :v"),
                   {"v": versao.version_id, "m": json.dumps({"items": {
                       "key": "cnpj", "label": "Empresa", "label_attribute": "razao_social"}})})
    sessao.commit()
    ag, _ = _maquina(cliente, sessao)
    _inventario(sessao, ag)
    base = f"{API}/automations/{versao.automation_id}/dados"
    conteudo = arquivo.read_bytes()
    envio_id = cliente.post(f"{base}/envios", json={"nome": "empresas.db", "tamanho": len(conteudo)}).json()["id"]
    cliente.put(f"{base}/envios/{envio_id}?inicio=0", content=conteudo, headers={"Content-Type": "application/octet-stream"})
    assert cliente.post(f"{base}/envios/{envio_id}/concluir").status_code == 200
    escolha = cliente.put(f"{base}/preparacao", json={"maquina_id": ag.machine_id, "tipo": "importar", "envio_id": envio_id})
    assert escolha.json()["preparacao"]["cadastro"] == {"criados": 2, "alterados": 0, "iguais": 0}
    itens = f"{API}/automations/{versao.automation_id}/itens"
    assert {i["chave"] for i in cliente.get(itens).json()["itens"]} >= {"00123456000101"}
    previa = cliente.post(f"{itens}/importar/previa", files={"arquivo": ("empresas.db", conteudo)})  # o mesmo, pela aba Itens
    assert previa.status_code == 200 and previa.json()["iguais"] == 2 and not previa.json()["erros"]
