"""O Portal Biason se atualiza sozinho (Fase 4), pelo lado do Portal, no banco de teste.

As versões ficam numa pasta temporária (``AGENT_VERSOES_DIR``), assinadas pela ferramenta de publicação deste PC
(``tools/publicacao``) com a chave ``agent`` de teste, declarada pela raiz de teste. O Portal confere cada pasta pela
cadeia inteira, põe a versão nova no piloto, manda o estado desejado à máquina (no formato do contrato, conferido pelo
Agent simulado) e pausa a versão quando uma máquina conta que voltou para a anterior.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from tests.db.confianca_de_teste import AGENT, CONTEUDO, garantir_declaracao
from tests.db.test_agent_cadastro import (  # noqa: F401 - _limite_de_agents_folgado é fixture autouse
    BASE,
    _auditoria,
    _limite_de_agents_folgado,
    abrir_sessao,
    aprovar,
    pedir_cadastro,
)
from tests.db.test_agent_gateway import _connect, aberto, gateway  # noqa: F401 - gateway é fixture

FERRAMENTAS = Path(__file__).resolve().parents[3] / "tools"
for _pasta in ("publicacao", "raiz"):
    if str(FERRAMENTAS / _pasta) not in sys.path:
        sys.path.insert(0, str(FERRAMENTAS / _pasta))

import publicacao  # noqa: E402


def _agora() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@pytest.fixture
def pasta(tmp_path_factory, monkeypatch, sessao):
    from infrastructure.config import get_settings

    versoes = tmp_path_factory.mktemp("versoes")
    monkeypatch.setenv("AGENT_VERSOES_DIR", str(versoes))
    get_settings.cache_clear()
    sessao.execute(text("DELETE FROM estados_desejados"))
    sessao.execute(text("DELETE FROM agent_versoes"))
    sessao.commit()
    garantir_declaracao(sessao)
    yield versoes
    sessao.rollback()
    sessao.execute(text("DELETE FROM estados_desejados"))
    sessao.execute(text("DELETE FROM agent_versoes"))
    sessao.commit()
    get_settings.cache_clear()


def _publicar(pasta: Path, versao: str, *, minima: str = "0.0.0", chave: Any = AGENT) -> Path:
    """O que o montar.ps1 -Publicar deixa no projeto: nucleo.zip + manifesto-assinado.json."""
    nucleo = pasta.parent / f"nucleo-{versao}-{uuid.uuid4().hex[:6]}"
    (nucleo / "runtimes").mkdir(parents=True)
    (nucleo / "PortalBiason.Nucleo.exe").write_bytes(b"MZ nucleo " + versao.encode())
    (nucleo / "runtimes" / "e_sqlite3.dll").write_bytes(b"sqlite " + versao.encode())
    publicacao.assinar_versao(nucleo, versao, minima, chave, pasta / versao, commit="b" * 40)
    return pasta / versao


def _maquina(cliente, anel: str | None = None):
    m = pedir_cadastro(cliente)
    aprovado = aprovar(cliente, m)
    machine_id = aprovado["maquina"]["id"]
    if anel:
        r = cliente.put(f"/api/v1/maquinas/{machine_id}/anel", json={"anel": anel})
        assert r.status_code == 200, r.text
    return m, machine_id


def _proximo_estado(ws) -> dict[str, Any]:
    """O próximo ``agent.desired_state`` (o que chegou antes e ficou guardado também conta)."""
    for i, corpo in enumerate(ws.guardados):
        if corpo["message_type"] == "agent.desired_state":
            return ws.guardados.pop(i)
    while True:
        corpo = ws.mensagem()
        if corpo["message_type"] == "agent.desired_state":
            return corpo


def _visao(cliente) -> dict[str, Any]:
    r = cliente.get("/api/v1/agents/versoes")
    assert r.status_code == 200, r.text
    return r.json()


def test_versao_nova_vai_ao_piloto_e_a_volta_numa_maquina_pausa_a_versao(cliente, sessao, gateway, pasta) -> None:
    _publicar(pasta, "0.20.0")
    _publicar(pasta, "0.21.0", minima="0.20.0")
    _publicar(pasta, "0.22.0", chave=CONTEUDO)                                       # chave de outro papel
    (_publicar(pasta, "0.23.0") / "nucleo.zip").write_bytes(b"PK trocado")            # pacote trocado
    (pasta / "0.24.0").mkdir()                                                        # pasta sem os arquivos
    (pasta / "nao-e-versao").mkdir()
    (pasta / "LEIA-ME.txt").write_text("não conta", encoding="utf-8")

    visao = _visao(cliente)
    assert {x["versao"]: (x["situacao"], x["recusa"]) for x in visao["versoes"]} == {
        "0.24.0": ("recusada", "PASTA_INCOMPLETA"), "0.23.0": ("recusada", "TAMANHO_DIFERENTE"),
        "0.22.0": ("recusada", "PAPEL_ERRADO"), "0.21.0": ("piloto", None), "0.20.0": ("piloto", None)}
    assert visao["aneis"] == {"piloto": "0.21.0", "estavel": None} and visao["piso"] == "0.20.0"
    nova = next(x for x in visao["versoes"] if x["versao"] == "0.21.0")
    assert nova["commit"] == "b" * 40 and nova["promocao_automatica_em"] is not None

    m, machine_id = _maquina(cliente, "piloto")
    assert cliente.put(f"/api/v1/maquinas/{machine_id}/anel", json={"anel": "beta"}).status_code == 422
    assert next(x for x in cliente.get("/api/v1/maquinas").json()["maquinas"] if x["id"] == machine_id)["anel"] == "piloto"

    with aberto(cliente, m) as ws:
        connect = _connect(m, ws.instancia, desired_state_revision_applied=0)
        ws.ws.send_text(json.dumps(connect))
        conectado = ws.mensagem()
        assert conectado["message_type"] == "agent.connected"
        assert conectado["payload"]["desired_agent_version"] == "0.21.0"
        estado = _proximo_estado(ws)["payload"]
        assert estado["agent"] == {"version": "0.21.0", "minimum_version": "0.20.0"}
        assert (estado["machine_id"], estado["ring"], estado["machine_type"]) == (machine_id, "piloto", "dedicada")
        revisao = estado["revision"]

        # A máquina conta que a 0.21 caiu e ela voltou para a anterior: a versão pausa e o piloto volta para a 0.20.
        item = {"kind": "agent", "key": "portal-biason", "version": "0.21.0", "state": "voltou_para_anterior",
                "since": _agora(), "error_code": "NUCLEO_CAIU"}
        enviada = ws.enviar("agent.desired_state.status", {"revision_applied": revisao, "revision_target": revisao,
                                                           "observed_at": _agora(), "items": [item]})
        ack = ws.resposta(enviada)
        assert ack["message_type"] == "portal.ack" and ack["payload"]["result"]["pausou_versao"] is True
        depois = _proximo_estado(ws)["payload"]
        assert depois["agent"]["version"] == "0.20.0" and depois["revision"] == revisao + 1

        # Contar de novo não pausa de novo nem gera revisão.
        de_novo = ws.enviar("agent.desired_state.status", {"revision_applied": revisao, "revision_target": revisao + 1,
                                                           "observed_at": _agora(), "items": [item]})
        assert ws.resposta(de_novo)["payload"]["result"]["pausou_versao"] is False

    visao = _visao(cliente)
    pausada = next(x for x in visao["versoes"] if x["versao"] == "0.21.0")
    assert pausada["situacao"] == "pausada" and m.nome in pausada["motivo_da_pausa"] and "NUCLEO_CAIU" in pausada["motivo_da_pausa"]
    assert visao["aneis"]["piloto"] == "0.20.0"
    linha = next(x for x in visao["maquinas"] if x["maquina_id"] == machine_id)
    assert linha["desejada"] == "0.20.0" and linha["andamento"]["state"] == "voltou_para_anterior"
    assert linha["revisao"] == revisao + 1 and linha["anel"] == "piloto"
    auditoria = _auditoria(sessao, "agent.versao.pausada", "0.21.0")
    assert len(auditoria) == 1 and "NUCLEO_CAIU" in auditoria[0]["metadados"]["motivo"]


def test_promover_pausar_retomar_e_promocao_automatica_em_24_h(cliente, sessao, pasta) -> None:
    from modules.fleet.infrastructure.versoes_do_agent import montar_estado_desejado

    _publicar(pasta, "0.30.0")
    _publicar(pasta, "0.31.0")
    m_piloto, piloto = _maquina(cliente, "piloto")
    _, estavel = _maquina(cliente)  # anel padrão: estável
    assert _visao(cliente)["aneis"] == {"piloto": "0.31.0", "estavel": None}

    def desejada(machine_id: str) -> str | None:
        sessao.expire_all()
        linha = sessao.execute(text("SELECT documento FROM estados_desejados WHERE machine_id = :m"), {"m": machine_id}).first()
        return linha[0]["agent"]["version"] if linha else None

    assert desejada(piloto) == "0.31.0" and desejada(estavel) is None  # estável ainda sem versão: nada pedido

    r = cliente.post("/api/v1/agents/versoes/0.30.0/promover")
    assert r.status_code == 200 and r.json()["aneis"] == {"piloto": "0.31.0", "estavel": "0.30.0"}
    assert desejada(estavel) == "0.30.0"

    r = cliente.post("/api/v1/agents/versoes/0.31.0/pausar", json={"motivo": "esperando a correção do log"})
    assert r.status_code == 200 and r.json()["aneis"]["piloto"] == "0.30.0"
    assert desejada(piloto) == "0.30.0"
    r = cliente.post("/api/v1/agents/versoes/0.31.0/retomar")
    assert r.status_code == 200 and r.json()["aneis"]["piloto"] == "0.31.0"
    assert cliente.post("/api/v1/agents/versoes/9.9.9/promover").status_code == 404

    # 24 h no piloto sem ninguém nela: não promove. Com a máquina piloto nela: promove sozinha.
    sessao.execute(text("UPDATE agent_versoes SET piloto_desde = now() - interval '25 hours' WHERE versao = '0.31.0'"))
    sessao.commit()
    estado = montar_estado_desejado(sessao)
    assert estado.versoes.promover_vencidas() == []
    sessao.execute(text("UPDATE agents SET current_version = '0.31.0' WHERE id = :a"), {"a": m_piloto.agent_id})
    sessao.commit()
    estado = montar_estado_desejado(sessao)
    assert estado.versoes.promover_vencidas() == ["0.31.0"]
    estado.atualizar()
    sessao.commit()
    assert desejada(estavel) == "0.31.0"
    promovida = _auditoria(sessao, "agent.versao.promovida", "0.31.0")
    assert promovida and promovida[-1]["metadados"]["automatica"] is True


def test_o_agent_so_baixa_versao_valida_e_com_a_sessao(cliente, sessao, pasta) -> None:
    valida = _publicar(pasta, "0.40.0")
    (_publicar(pasta, "0.41.0") / "nucleo.zip").write_bytes(b"PK trocado")
    m, _ = _maquina(cliente)
    cabecalho = {"Authorization": f"Bearer {abrir_sessao(cliente, m).json()['token']}"}

    manifesto = cliente.get(f"{BASE}/agent/versoes/0.40.0/manifesto", headers=cabecalho)
    assert manifesto.status_code == 200 and manifesto.content == (valida / "manifesto-assinado.json").read_bytes()
    pacote = cliente.get(f"{BASE}/agent/versoes/0.40.0/pacote", headers=cabecalho)
    assert pacote.status_code == 200 and pacote.content == (valida / "nucleo.zip").read_bytes()

    assert cliente.get(f"{BASE}/agent/versoes/0.41.0/pacote", headers=cabecalho).status_code == 404
    assert cliente.get(f"{BASE}/agent/versoes/9.9.9/manifesto", headers=cabecalho).status_code == 404
    assert cliente.get(f"{BASE}/agent/versoes/0.40.0/pacote").status_code == 401
    assert _auditoria(sessao, "agent.versao.recusada", "0.41.0")


def test_o_agent_so_baixa_runtime_valido_e_com_a_sessao(cliente, sessao, pasta, tmp_path) -> None:
    """O Python das automações (Fase 5): ``agent/runtimes/<chave>/<versao>/``, assinado com a chave de conteúdo."""
    import os

    runtimes = Path(os.environ["AGENT_RUNTIMES_DIR"])
    python = tmp_path / "python"
    (python / "Lib").mkdir(parents=True)
    (python / "python.exe").write_bytes(b"MZ python")
    (python / "Lib" / "os.py").write_bytes(b"# os")
    valido = publicacao.assinar_runtime(python, "3.99.1", CONTEUDO, runtimes / "python" / "3.99.1",
                                        versao_do_python=lambda _: "3.99.1").parent
    # Assinado com a chave do Agent (papel errado) e numa pasta de outra versão: o Portal não entrega.
    publicacao.assinar_runtime(python, "3.99.2", AGENT, runtimes / "python" / "3.99.2", versao_do_python=lambda _: "3.99.2")
    publicacao.assinar_runtime(python, "3.99.3", CONTEUDO, tmp_path / "3.99.3", versao_do_python=lambda _: "3.99.3")
    (runtimes / "python" / "3.99.4").mkdir(parents=True)
    for nome in ("runtime.zip", "manifesto-assinado.json"):
        (runtimes / "python" / "3.99.4" / nome).write_bytes((tmp_path / "3.99.3" / nome).read_bytes())
    m, _ = _maquina(cliente)
    cabecalho = {"Authorization": f"Bearer {abrir_sessao(cliente, m).json()['token']}"}

    manifesto = cliente.get(f"{BASE}/runtimes/python/3.99.1/manifesto", headers=cabecalho)
    assert manifesto.status_code == 200 and manifesto.content == (valido / "manifesto-assinado.json").read_bytes()
    pacote = cliente.get(f"{BASE}/runtimes/python/3.99.1/pacote", headers=cabecalho)
    assert pacote.status_code == 200 and pacote.content == (valido / "runtime.zip").read_bytes()

    for versao in ("3.99.2", "3.99.4", "9.9.9"):
        assert cliente.get(f"{BASE}/runtimes/python/{versao}/pacote", headers=cabecalho).status_code == 404, versao
    assert cliente.get(f"{BASE}/runtimes/..%2F..%2Fsegredo/3.99.1/pacote", headers=cabecalho).status_code == 404
    assert cliente.get(f"{BASE}/runtimes/python/3.99.1/pacote").status_code == 401
    assert _auditoria(sessao, "agent.runtime.recusado", "python/3.99.2")


def test_maquina_em_observacao_recebe_o_eco_como_auto_teste(cliente, sessao, pasta) -> None:
    """Plano 9.2 (Fase 5): a máquina conta que entrou em observação com a versão nova; o Portal pede o eco preso a ela,
    uma vez por versão. Sem o eco publicado e assinado, não pede nada (a observação segue só pela conexão e pelo tempo)."""
    from modules.fleet.infrastructure.versoes_do_agent import montar_estado_desejado
    from tests.db.test_agent_execucao import _agent_com_sessao, _automacao_com_pacote

    ag, _ = _agent_com_sessao(cliente, sessao)
    estado = montar_estado_desejado(sessao)
    estado.repo.gravar_estado(ag.machine_id, 1, {"revision": 1}, datetime.now(UTC))  # o Portal já mandou o estado desejado
    sessao.commit()

    def observacao(versao: str) -> dict[str, Any]:
        return {"revision_applied": 1, "items": [{"kind": "agent", "state": "em_observacao", "version": versao}]}

    sessao.execute(text("UPDATE catalogo_publicacoes SET chave = 'outra.automacao' WHERE chave = 'biason.eco'"))
    sessao.commit()
    assert "auto_teste" not in montar_estado_desejado(sessao).receber_andamento(ag.agent_id, observacao("0.50.0"))

    eco, _, _, _, _ = _automacao_com_pacote(sessao)
    sessao.execute(text("UPDATE catalogo_publicacoes SET chave = 'biason.eco' WHERE automation_version_id IN"
                        " (SELECT id FROM automation_versions WHERE automation_id = :a)"), {"a": eco})
    # Como o eco de verdade (agent/eco/automation.yaml): sem cadastro de itens.
    sessao.execute(text("UPDATE automation_versions SET manifest = manifest - 'items' - 'itens' WHERE automation_id = :a"), {"a": eco})
    sessao.commit()
    try:
        primeiro = montar_estado_desejado(sessao).receber_andamento(ag.agent_id, observacao("0.51.0"))
        sessao.commit()
        assert primeiro.get("auto_teste"), primeiro
        presas = sessao.execute(text(
            "SELECT t.required_machine_id, e.origin FROM task_executions t JOIN orchestration_executions e ON e.id = t.execution_id"
            " WHERE t.execution_id = :e"), {"e": primeiro["auto_teste"]}).all()
        assert presas and all(tuple(p) == (ag.machine_id, "auto_teste") for p in presas), presas
        # A mesma observação contada de novo (a cada sinal) não pede outro eco.
        assert "auto_teste" not in montar_estado_desejado(sessao).receber_andamento(ag.agent_id, observacao("0.51.0"))
    finally:
        sessao.rollback()
        sessao.execute(text("UPDATE catalogo_publicacoes SET chave = 'outra.automacao' WHERE chave = 'biason.eco'"))
        sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE status IN ('queued', 'ready')"))
        sessao.commit()
