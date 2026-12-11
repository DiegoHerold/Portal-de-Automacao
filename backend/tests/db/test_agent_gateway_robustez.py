"""Robustez do gateway do Agent pelo WebSocket real (Fase 1, Pacote E).

O mesmo Portal em subprocesso do teste de aceite (``tests/db/portal_real.py``: uvicorn em HTTPS com a
CA de teste, ``--ws-max-size 1048576``, saída estrita, banco descartável) e o Agent simulado
(``tools/agent_simulado``). Os casos em processo (com limites menores e esperas encurtadas) estão em
``test_agent_gateway.py``; aqui vale o que só o servidor de verdade mostra: os limites reais do
contrato, o corte do quadro pelo uvicorn e o reenvio com as esperas reais.

- Cada exemplo válido Agent → Portal de ``contracts/examples`` recebe ``portal.ack`` (com os ids
  trocados pelos desta conexão; o ``agent.connect`` vira o próprio handshake) e cada inválido recebe
  ``portal.error`` com o código esperado, sem a conexão cair. A recusa devolve o job à fila.
- 20 mensagens/s com rajada 40: acima, ``RATE_LIMITED`` com ``retry_after_ms``.
- Lote de ~960 KB aceito; acima de 1 000 000 bytes, ``MESSAGE_TOO_LARGE`` sem cair; quadro acima de
  1 MiB fecha com 1009 (o uvicorn corta); binário fecha com 1003; identidade trocada, 1008.
- Comando sem ack é reenviado com o mesmo ``message_id`` e espera crescente (5 s e 10 s, ±20 %).
- Tela pelo modo direto e pelo modo agente nunca ao mesmo tempo na mesma máquina (ADR-019).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from modules.dispatch.api.fila import despachar_agora
from modules.dispatch.application.use_cases.job_tokens import IssueJobToken
from modules.dispatch.infrastructure.repositories.sqlalchemy_job_tokens import SqlAlchemyJobTokenStore
from modules.shared.infrastructure.contracts import AGENT_TO_PORTAL, CONTRACTS_ROOT, validate_message
from tests.db.portal_real import agent, agent_conectado, aprovar
from tests.db.semente import (
    Agente,
    Roteiro,
    execucao,
    instancia_com_sinal,
    instancia_direta,
    ofertar_agora,
    tentativa_agente,
)
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_execucao import (  # noqa: F401 - _so_as_maquinas_do_cenario é fixture autouse
    _automacao_com_pacote,
    _item,
    _linha,
    _pedir,
    _so_as_maquinas_do_cenario,
)
from tools.agent_simulado import AgentSimulado

_MESSAGE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{7,127}")


def _exemplos(tipo: str) -> dict[str, dict[str, Any]]:
    """``contracts/examples/<valid|invalid>/agent-to-portal``: nome do arquivo (sem ``.json``) → exemplo."""
    pasta = CONTRACTS_ROOT / "examples" / tipo / "agent-to-portal"
    return {caminho.stem: json.loads(caminho.read_text(encoding="utf-8")) for caminho in sorted(pasta.glob("*.json"))}


def _com_esta_conexao(ag: AgentSimulado, mensagem: Any, problemas: tuple[str, ...] = ()) -> Any:
    """O envelope do exemplo com a identidade desta conexão, ``message_id`` novo e ``sent_at`` de agora.
    O campo que é o problema do exemplo (inválido) fica como veio."""
    nova = copy.deepcopy(mensagem)
    if not isinstance(nova, dict):
        return nova
    trocas = {"message_id": f"msg_{uuid.uuid4().hex}", "sent_at": ag.agora(), "agent_id": ag.agent_id,
              "agent_instance_id": ag.agent_instance_id}
    for campo, valor in trocas.items():
        if campo in nova and f"/{campo}" not in problemas:
            nova[campo] = valor
    return nova


def _ofertar(sessao, ag: AgentSimulado, job_id: str) -> dict[str, Any]:
    """Fila → despacho → oferta (como o Celery faz), e a oferta que chegou ao Agent pelo WebSocket."""
    entregues = [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_id]
    assert [(e["modo"], e["executor"]) for e in entregues] == [("agente", ag.agent_id)], entregues
    assert any(r.task_execution_id == job_id and r.scheduled for r in ofertar_agora(sessao).results)
    return ag.receber("execution.offer", quando=lambda p: p.get("task_execution_id") == job_id)["payload"]


def _comando_guardado(sessao, ag: AgentSimulado) -> tuple[str, int]:
    """Um comando já entregue uma vez e esperando o próximo reenvio (daqui a 1 h): o ack do Agent é que
    o fecha. Devolve (command_id, command_sequence)."""
    sequencia = sessao.execute(text("SELECT coalesce(max(command_sequence), 0) + 1 FROM agent_commands WHERE agent_id = :a"),
                               {"a": ag.agent_id}).scalar_one()
    command_id = str(uuid.uuid4())
    sessao.execute(text(
        "INSERT INTO agent_commands (id, agent_id, agent_instance_id, command_sequence, message_type, payload, status,"
        " correlation_id, available_at, sent_at, expires_at, attempts) VALUES (:i, :a, :ai, :s,"
        " 'agent.capabilities.request', '{}', 'sent', :i, now() + interval '1 hour', now(), now() + interval '1 hour', 1)"),
        {"i": command_id, "a": ag.agent_id, "ai": ag.agent_instance_id, "s": sequencia})
    sessao.commit()
    return command_id, sequencia


# --------------------------------------------------------------------------- exemplos do contrato


def test_cada_exemplo_valido_recebe_portal_ack_e_a_recusa_devolve_o_job(portal_real, cliente, sessao) -> None:
    from tests.db.test_fase4_acompanhar import jpeg

    validos = _exemplos("valid")
    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag = agent(portal_real)
    try:
        ag.cadastrar()
        assert aprovar(cliente, ag).status_code == 200
        ag.aguardar_aprovacao()
        # O exemplo do agent.connect é o handshake desta conexão (depois dele, connect é STATE_CONFLICT).
        conectado = ag.conectar(**validos["agent.connect"]["mensagem"]["payload"])
        assert conectado["message_type"] == "agent.connected"
        machine_id = ag.sessao["machine_id"]
        feitos = {"agent.connect"}

        def mandar(nome: str, **trocar: Any) -> dict[str, Any]:
            envelope = _com_esta_conexao(ag, validos[nome]["mensagem"])
            envelope["payload"].update(trocar)
            ag.enviar_envelope(envelope)
            resposta = ag.resposta(envelope)
            assert resposta["message_type"] == "portal.ack", (nome, resposta["payload"])
            assert resposta["payload"]["message_id"] == envelope["message_id"]
            feitos.add(nome)
            return resposta["payload"]

        # Presença e estado da máquina (sem referência a outra entidade do Portal).
        for nome in ("agent.heartbeat", "agent.heartbeat--minimo", "agent.profile.updated", "agent.capacity.updated",
                     "agent.capabilities.updated", "agent.desired_state.status", "agent.update.progress",
                     "agent.sync_state"):
            mandar(nome)
        # Relatório da implantação (Fase 4): fica o último da máquina, chave e versão.
        assert mandar("agent.implantacao.relatorio")["result"] == {"guardado": True}
        assert tuple(_linha(sessao, "SELECT situacao, revisao FROM implantacoes_de_maquina WHERE machine_id = :m"
                                    " AND chave = 'relatorio-folha' AND versao = '1.0.0'", m=machine_id)) == ("reprovada", 42)

        # Andamento nos dados (ADR-071) de uma operação que o Portal não conhece: recebido e ignorado, nada muda.
        assert mandar("agent.dados.andamento")["result"]["estado"] == "concluido"

        # Acks de dois comandos deste Agent: feito e vencido.
        feito, seq_feito = _comando_guardado(sessao, ag)
        vencido, seq_vencido = _comando_guardado(sessao, ag)
        mandar("agent.command.ack", command_id=feito, command_sequence=seq_feito)
        mandar("agent.command.ack--vencido", command_id=vencido, command_sequence=seq_vencido)
        estados = dict(sessao.execute(text("SELECT id, status FROM agent_commands WHERE id IN (:a, :b)"),
                                      {"a": feito, "b": vencido}).all())
        assert estados == {feito: "acknowledged", vencido: "failed"}

        # Diagnóstico pedido pelo Portal (outro processo) e a resposta do Agent.
        pedido = cliente.post(f"/api/v1/agents/{ag.agent_id}/diagnostics", json={"reason": "teste de robustez"})
        assert pedido.status_code == 200, pedido.text
        comando = ag.receber("agent.diagnostic.request")
        assert comando["command"]["command_id"] == pedido.json()["command"]["id"]
        mandar("agent.diagnostic.result", command_id=comando["command"]["command_id"])

        # Recusa (AGENT_UPDATING): não é falha; o job volta para a fila com espera e sem trava.
        job_recusado = _pedir(cliente, version_id, [_item("8101", "8101")])["jobs"][0]["job_id"]
        oferta = _ofertar(sessao, ag, job_recusado)
        mandar("execution.rejected", execution_offer_id=oferta["execution_offer_id"],
               execution_attempt_id=oferta["execution_attempt_id"], task_execution_id=job_recusado)
        status, disponivel = _linha(sessao, "SELECT status, available_at FROM task_executions WHERE id = :t", t=job_recusado)
        assert status == "queued" and disponivel > datetime.now(UTC)
        assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE execution_attempt_id = :a AND status = 'active'",
                      a=oferta["execution_attempt_id"])[0] == 0
        assert _linha(sessao, "SELECT status, rejection_code FROM execution_offers WHERE id = :o",
                      o=oferta["execution_offer_id"]) == ("rejected", "AGENT_UPDATING")

        # Aceite e o ciclo inteiro de uma tentativa, cada passo pelo exemplo do contrato.
        job = _pedir(cliente, version_id, [_item("8102", "8102")])["jobs"][0]["job_id"]
        oferta = _ofertar(sessao, ag, job)
        tentativa = oferta["execution_attempt_id"]
        mandar("execution.accepted", execution_offer_id=oferta["execution_offer_id"], execution_attempt_id=tentativa)
        commit = ag.receber("execution.commit", quando=lambda p: p.get("execution_attempt_id") == tentativa)["payload"]
        renovado = mandar("execution.lease.renew", execution_attempt_id=tentativa, lease_id=commit["lease_id"])
        assert renovado["result"]["status"] == "active"
        mandar("execution.started", execution_offer_id=oferta["execution_offer_id"], execution_attempt_id=tentativa)
        lote = mandar("execution.event.batch", execution_attempt_id=tentativa)
        assert lote["result"]["accepted_events"] == 4
        imagem = jpeg()
        sha256 = hashlib.sha256(imagem).hexdigest()
        criado = mandar("artifact.created", artifact_id=f"art_{uuid.uuid4().hex}", execution_attempt_id=tentativa,
                        size_bytes=len(imagem), sha256=sha256)["result"]
        assert ag.subir(criado, imagem, "image/jpeg").status_code == 200
        mandar("artifact.uploaded", artifact_id=criado["artifact"]["id"], execution_attempt_id=tentativa,
               upload_session_id=criado["upload_session_id"], size_bytes=len(imagem), sha256=sha256)
        assert tuple(_linha(sessao, "SELECT status, origem FROM step_images WHERE imagem_id = 'img_8f2c1a'"
                                    " AND execution_attempt_id = :a", a=tentativa)) == ("pronta", "agente")
        desistiu = ag.pedir("artifact.created", {"execution_attempt_id": tentativa, "name": "saida/log.txt",
                                                 "content_type": "text/plain", "size_bytes": 10})["result"]
        mandar("artifact.failed", artifact_id=desistiu["artifact"]["id"], execution_attempt_id=tentativa,
               upload_session_id=desistiu["upload_session_id"])
        mandar("execution.completed", execution_attempt_id=tentativa)
        assert _linha(sessao, "SELECT status FROM task_executions WHERE id = :t", t=job)[0] == "succeeded"

        # Os outros fins, cada um numa tentativa rodando deste Agent.
        for nome in ("execution.failed", "execution.cancelled", "execution.timed_out"):
            _, outro_job = execucao(sessao, version_id, datetime.now(UTC))
            rodando = tentativa_agente(sessao, outro_job, Agente(ag.agent_id, ag.agent_instance_id, machine_id))
            mandar(nome, execution_attempt_id=rodando)

        assert feitos == set(validos), set(validos) - feitos
        assert ag.violacoes == []
    finally:
        ag.fechar()
    print(f"\n{len(validos)} exemplos válidos Agent -> Portal: portal.ack em todos (o agent.connect como handshake);"
          " a recusa AGENT_UPDATING devolveu o job à fila com espera e sem trava")


def test_cada_exemplo_invalido_recebe_portal_error_e_a_conexao_continua(portal_real, cliente, sessao) -> None:
    invalidos = _exemplos("invalid")
    ag = agent_conectado(portal_real, cliente)
    try:
        codigos: dict[str, str] = {}
        for nome, exemplo in invalidos.items():
            esperado = exemplo["erro_esperado"]["codigo"]
            original = validate_message(exemplo["mensagem"], AGENT_TO_PORTAL)
            assert original is not None and original.code == esperado, (nome, original)
            mensagem = _com_esta_conexao(ag, exemplo["mensagem"], original.paths)
            erro = validate_message(mensagem, AGENT_TO_PORTAL)
            assert erro is not None and erro.code == esperado, (nome, erro)
            ag.enviar_cru(mensagem)
            correlacionavel = isinstance(mensagem, dict) and isinstance(mensagem.get("message_id"), str) \
                and _MESSAGE_ID.fullmatch(mensagem["message_id"])
            resposta = ag.resposta(mensagem["message_id"]) if correlacionavel else ag.receber("portal.error")
            assert resposta["message_type"] == "portal.error", (nome, resposta)
            assert resposta["payload"]["code"] == esperado and resposta["payload"]["fatal"] is False, (nome, resposta)
            codigos[nome] = esperado
        assert ag.heartbeat()["ok"] is True  # a conexão continua
        assert ag.violacoes == []
    finally:
        ag.fechar()
    print(f"\n{len(codigos)} exemplos inválidos: portal.error com o código esperado em cada um, sem cair"
          f" ({', '.join(sorted(set(codigos.values())))})")


# --------------------------------------------------------------------------- limites


def test_limite_de_mensagens_por_segundo(portal_real, cliente) -> None:
    ag = agent_conectado(portal_real, cliente)
    try:
        # 120 de uma vez: só passariam todos se o Portal processasse menos de 30 por segundo (aqui, uns 65), e
        # as recusas nunca chegam às 100 que derrubam a conexão.
        inicio = time.monotonic()
        enviadas = [ag.enviar("agent.heartbeat", {"observed_at": ag.agora()}) for _ in range(120)]
        respostas = [ag.resposta(e, timeout=30) for e in enviadas]
        duracao = time.monotonic() - inicio
        aceitas = [r for r in respostas if r["message_type"] == "portal.ack"]
        limitadas = [r for r in respostas if r["message_type"] == "portal.error"]
        assert limitadas, f"nenhuma recusa em {duracao:.2f}s"
        assert all(r["payload"]["code"] == "RATE_LIMITED" and r["payload"]["retry_after_ms"] > 0
                   and r["payload"]["retryable"] is True and r["payload"]["fatal"] is False for r in limitadas)
        # Cabem a rajada (40) e o que o balde encheu (20/s) enquanto o Portal processava.
        assert 40 <= len(aceitas) <= 40 + 20 * duracao + 1, (len(aceitas), duracao)
        espera = max(r["payload"]["retry_after_ms"] for r in limitadas[-3:]) / 1000
        time.sleep(espera + 0.05)
        assert ag.heartbeat()["ok"] is True  # passada a espera, entra
        assert ag.violacoes == []
    finally:
        ag.fechar()
    print(f"\nlimite por segundo: 120 heartbeats em {duracao:.2f}s -> {len(aceitas)} aceitos, {len(limitadas)} RATE_LIMITED"
          f" com retry_after_ms; depois da espera ({espera * 1000:.0f} ms) entra de novo")


def test_lote_de_960_kb_passa_e_acima_de_1_000_000_bytes_e_recusado(portal_real, cliente, sessao) -> None:
    _, version_id, *_ = _automacao_com_pacote(sessao)
    ag = agent_conectado(portal_real, cliente)
    try:
        _, job = execucao(sessao, version_id, datetime.now(UTC))
        tentativa = tentativa_agente(sessao, job, Agente(ag.agent_id, ag.agent_instance_id, ag.sessao["machine_id"]))
        eventos = [{"event_id": f"evt_{n}", "event_sequence": n, "event_type": "log", "level": "INFO",
                    "occurred_at": ag.agora(), "payload": {"message": "x" * 60_000}} for n in range(1, 17)]
        lote = ag.envelope("execution.event.batch", {"execution_attempt_id": tentativa, "events": eventos})
        tamanho = len(json.dumps(lote, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        assert 960_000 < tamanho < 1_000_000, tamanho
        ag.enviar_envelope(lote)
        ack = ag.resposta(lote)
        assert ack["message_type"] == "portal.ack", ack
        assert ack["payload"]["result"]["accepted_events"] == 16

        grande = ag.envelope("execution.event.batch", {"execution_attempt_id": tentativa, "events": [
            {**e, "event_sequence": e["event_sequence"] + 100, "event_id": f"evt_g{e['event_sequence']}",
             "payload": {"message": "y" * 63_000}} for e in eventos]})
        tamanho_grande = len(json.dumps(grande, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        assert 1_000_000 < tamanho_grande < 1_048_576, tamanho_grande
        ag.enviar_cru(grande)  # o simulador não manda isto por engano: só cru
        recusa = ag.resposta(grande)
        assert recusa["message_type"] == "portal.error" and recusa["payload"]["code"] == "MESSAGE_TOO_LARGE", recusa
        assert recusa["payload"]["fatal"] is False
        assert ag.heartbeat()["ok"] is True
        assert _linha(sessao, "SELECT count(*) FROM execution_events WHERE execution_attempt_id = :a", a=tentativa)[0] == 16
        assert ag.violacoes == []
    finally:
        ag.fechar()
    print(f"\nlote de {tamanho} bytes aceito (16 eventos); {tamanho_grande} bytes: MESSAGE_TOO_LARGE sem cair")


def test_o_que_fecha_a_conexao_no_servidor_real(portal_real, cliente) -> None:
    ag = agent_conectado(portal_real, cliente)
    codigos: dict[str, int | None] = {}
    try:
        ag.enviar_cru("x" * (1_048_576 + 1))  # quadro acima de 1 MiB: o uvicorn corta (--ws-max-size)
        codigos["quadro > 1 MiB"] = ag.esperar_queda(timeout=10).codigo

        ag.conectar()
        ag.enviar_cru(b"\x00\x01")
        codigos["binário"] = ag.esperar_queda(timeout=10).codigo

        ag.conectar()
        trocada = ag.envelope("agent.heartbeat", {"observed_at": ag.agora()})
        trocada["agent_instance_id"] = f"agi_{uuid.uuid4().hex}"
        ag.enviar_cru(trocada)
        erro = ag.resposta(trocada)
        assert erro["payload"]["code"] == "IDENTITY_MISMATCH" and erro["payload"]["fatal"] is True
        codigos["identidade trocada"] = ag.esperar_queda(timeout=10).codigo
        assert ag.violacoes == []
    finally:
        ag.fechar()
    assert codigos == {"quadro > 1 MiB": 1009, "binário": 1003, "identidade trocada": 1008}, codigos
    print(f"\nfecham no servidor real: {codigos}")


# --------------------------------------------------------------------------- comandos


def test_comando_sem_ack_e_reenviado_com_o_mesmo_message_id_e_espera_crescente(portal_real, cliente, sessao) -> None:
    ag = agent_conectado(portal_real, cliente, confirmar_comandos=False)
    try:
        pedido = cliente.post(f"/api/v1/agents/{ag.agent_id}/capabilities/refresh")
        assert pedido.status_code == 200, pedido.text
        command_id = pedido.json()["command"]["id"]
        limite = time.monotonic() + 30
        while len(ag.mensagens("agent.capabilities.request")) < 3:
            assert time.monotonic() < limite, ag.mensagens("agent.capabilities.request")
            time.sleep(0.1)
        entregas = ag.mensagens("agent.capabilities.request")[:3]
        corpos = [e.mensagem for e in entregas]
        assert {c["message_id"] for c in corpos} == {f"msg_{command_id}"}
        assert [c["command"]["attempt"] for c in corpos] == [1, 2, 3]
        assert all(c["correlation_id"] == command_id and "causation_id" not in c for c in corpos)
        primeira, segunda = (entregas[1].momento - entregas[0].momento, entregas[2].momento - entregas[1].momento)
        # 5 s e 10 s com ±20 % (fleet/domain/comandos.py), mais a volta do laço de entrega.
        assert 3.8 <= primeira <= 6.6 and 7.8 <= segunda <= 12.6 and segunda > primeira, (primeira, segunda)

        ack = ag.confirmar(corpos[0], "received")
        resposta = ag.resposta(ack)
        assert resposta["payload"]["result"] == {"command_id": command_id, "status": "acknowledged"}
        assert tuple(_linha(sessao, "SELECT status, attempts FROM agent_commands WHERE id = :c", c=command_id)) == (
            "acknowledged", 3)
        assert ag.violacoes == []
    finally:
        ag.fechar()
    print(f"\nreenvio: msg_{command_id[:8]}… nas 3 entregas, attempt 1-2-3, espera {primeira:.1f}s e depois {segunda:.1f}s;"
          " o ack fecha o comando")


# --------------------------------------------------------------------------- tela: direto e agente nunca juntos


def test_tela_pelo_direto_e_pelo_agente_nunca_ao_mesmo_tempo(portal_real, cliente, sessao) -> None:
    """ADR-019: automação de tela ocupa a máquina sozinha, somando os dois modos. A máquina tem o Agent
    (conectado de verdade) e uma instância direta da mesma automação (tipo B, como a Integração Contábil)."""
    automation_id, version_id, *_ = _automacao_com_pacote(sessao)
    ag = agent_conectado(portal_real, cliente)
    try:
        maquina = ag.sessao["machine_id"]
        direta = instancia_direta(sessao, automation_id, maquina)
        instancia_com_sinal(sessao, direta)

        # 1. O Agent está com a tela: o job do modo direto espera.
        job_agente = _pedir(cliente, version_id, [_item("8201", "8201")])["jobs"][0]["job_id"]
        oferta = _ofertar(sessao, ag, job_agente)
        commit = ag.aceitar(oferta)
        ag.iniciar(commit)
        job_direto = _pedir(cliente, version_id, [_item("8202", "8202")])["jobs"][0]["job_id"]
        sessao.execute(text("UPDATE task_executions SET requirements_snapshot = requirements_snapshot || '{\"externa\": true}'"
                            " WHERE id = :t"), {"t": job_direto})  # automação tipo B: só a instância direta roda
        sessao.commit()
        assert [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_direto] == []

        # 2. O Agent termina: o direto entra; agora é o job do Agent que espera.
        ag.concluir(commit, "ok")
        entregues = [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == job_direto]
        assert [(e["modo"], e["maquina_id"]) for e in entregues] == [("direto", maquina)]
        outro_do_agente = _pedir(cliente, version_id, [_item("8203", "8203")])["jobs"][0]["job_id"]
        assert [e for e in despachar_agora(sessao)["entregues"] if e["job_id"] == outro_do_agente] == []
        assert [r for r in ofertar_agora(sessao).results if r.task_execution_id == outro_do_agente] == []
        with pytest.raises(TimeoutError):
            ag.receber("execution.offer", timeout=2.5)
        travas = sessao.execute(text("SELECT l.execution_attempt_id, a.executor_type FROM resource_locks l"
                                     " JOIN execution_attempts a ON a.id = l.execution_attempt_id"
                                     " WHERE l.machine_id = :m AND l.status = 'active'"), {"m": maquina}).all()
        assert [t[1] for t in travas] == ["direct"], travas

        # 3. O direto termina pela rota dele (fim declarado): a tela fica livre e o job do Agent sai da espera.
        token = IssueJobToken(SqlAlchemyJobTokenStore(sessao)).execute(
            task_execution_id=job_direto, execution_attempt_id=travas[0][0], direct_instance_id=direta,
            now=datetime.now(UTC))
        sessao.commit()
        fim = Roteiro(datetime.now(UTC)).emitir("execucao.iniciada").emitir("execucao.concluida", situacao="ok").eventos
        assert cliente.post(f"/api/v1/direto/jobs/{job_direto}/eventos", json={"eventos": fim},
                            headers={"Authorization": f"Bearer {token}"}).status_code == 200
        assert _linha(sessao, "SELECT count(*) FROM resource_locks WHERE machine_id = :m AND status = 'active'",
                      m=maquina)[0] == 0
        commit = ag.aceitar(_ofertar(sessao, ag, outro_do_agente))
        ag.iniciar(commit)
        ag.concluir(commit, "ok")
        assert _linha(sessao, "SELECT status FROM task_executions WHERE id = :t", t=outro_do_agente)[0] == "succeeded"
        assert ag.violacoes == []
    finally:
        ag.fechar()
    print("\ntela: com o Agent na tela o job do direto espera; com o direto na tela o job do Agent espera"
          " (uma trava de tela por máquina, somando os dois modos); o direto termina e o do Agent vai")
