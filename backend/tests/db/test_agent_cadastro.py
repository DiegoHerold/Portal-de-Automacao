"""Cadastro e identidade do Agent novo (Fase 1, Pacote B), no PostgreSQL de teste.

A máquina pede o cadastro com a chave pública e o código de conferência, fica pendente, o
administrador digita o código e aprova (o que liga o Agent à máquina), e a cada conexão a máquina
troca um desafio assinado por uma sessão curta. Quarentena e revogar cortam na hora.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import text

from modules.shared.infrastructure.contracts import validate_document
from tests.db.semente import maquina, novo

BASE = "/api/v1/agent-gateway"


# --------------------------------------------------------------------------- a máquina simulada


def _codigo_de_referencia(pem: str) -> str:
    """Implementação de referência do código de conferência (independente da do Portal)."""
    der = serialization.load_pem_public_key(pem.encode()).public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    simbolos = base64.b32encode(hashlib.sha256(b"portal-automacoes/agent-enrollment/1\n" + der).digest()).decode()[:10]
    return f"{simbolos[:5]}-{simbolos[5:]}"


@dataclass
class Maquina:
    """O lado da máquina: chave P-256, pedido, desafio assinado e sessão."""

    nome: str = field(default_factory=lambda: f"MAQ-{uuid.uuid4().hex[:6]}")
    tem_tpm: bool = True
    ip: str = field(default_factory=lambda: f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}")
    privada: Any = field(default_factory=lambda: ec.generate_private_key(ec.SECP256R1()))
    pedido_id: str | None = None
    agent_id: str | None = None

    @property
    def pem(self) -> str:
        return self.privada.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()

    @property
    def codigo(self) -> str:
        return _codigo_de_referencia(self.pem)

    def corpo(self, **mudar: Any) -> dict[str, Any]:
        return {"machine_name": self.nome, "hostname": self.nome.lower(), "public_key": self.pem,
                "agent_version": "0.1.0", "has_tpm": self.tem_tpm, "installation_id": str(uuid.uuid4()),
                "verification_code": self.codigo, **mudar}

    def assinar(self, mensagem: str) -> str:
        return base64.b64encode(self.privada.sign(mensagem.encode(), ec.ECDSA(hashes.SHA256()))).decode()


def _cliente_do_ip(cliente, ip: str):
    """Outro TestClient no mesmo app (mesmo banco de teste), com o IP de origem escolhido."""
    from fastapi.testclient import TestClient

    return TestClient(cliente.app, client=(ip, 50000))


def pedir_cadastro(cliente, maquina_: Maquina | None = None) -> Maquina:
    m = maquina_ or Maquina()
    r = _cliente_do_ip(cliente, m.ip).post(f"{BASE}/enrollment", json=m.corpo())
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["status"] == "pending" and corpo["verification_code"] == m.codigo
    m.pedido_id, m.agent_id = corpo["enrollment_id"], corpo["agent_id"]
    return m


def aprovar(cliente, m: Maquina, **corpo: Any) -> dict[str, Any]:
    dados = {"codigo_conferencia": m.codigo, "nova_maquina": {"nome": m.nome}, "tipo": "dedicada", **corpo}
    r = cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar", json=dados)
    assert r.status_code == 200, r.text
    return r.json()


def desafio(cliente, m: Maquina, instancia: str) -> Any:
    return cliente.post(f"{BASE}/session/challenge", json={"agent_id": m.agent_id, "agent_instance_id": instancia})


def abrir_sessao(cliente, m: Maquina, instancia: str | None = None, *, assinar: Any = None) -> Any:
    instancia = instancia or f"agi_{uuid.uuid4().hex[:20]}"
    d = desafio(cliente, m, instancia)
    assert d.status_code == 200, d.text
    d = d.json()
    mensagem = f"portal-automacoes/agent/1|{m.agent_id}|{instancia}|{d['challenge_id']}|{d['nonce']}"
    assinatura = assinar(mensagem, d) if assinar else m.assinar(mensagem)
    return cliente.post(f"{BASE}/session", json={"agent_id": m.agent_id, "agent_instance_id": instancia,
                                                 "challenge_id": d["challenge_id"], "signature": assinatura})


def _auditoria(sessao_db, acao: str, recurso: str | None = None) -> list[dict[str, Any]]:
    sessao_db.expire_all()
    sql = "SELECT resource_id, metadata, after FROM audit_events WHERE action = :a"
    params: dict[str, Any] = {"a": acao}
    if recurso:
        sql += " AND resource_id = :r"
        params["r"] = recurso
    return [{"recurso": r, "metadados": m, "depois": d} for r, m, d in sessao_db.execute(text(sql + " ORDER BY occurred_at"), params)]


@pytest.fixture(autouse=True)
def _limite_de_agents_folgado(cliente, sessao):
    """O banco de teste é um só para a suíte e acumula Agents aprovados de outros testes.
    (Depende do ``cliente``: o app carrega todos os modelos antes de gravar o limite.)"""
    from tests.db.test_limites_e_limpeza import _definir_limite

    _definir_limite(sessao, "agent.max_registered", 10000)
    yield
    _definir_limite(sessao, "agent.max_registered", 100)


# --------------------------------------------------------------------------- pedido


def test_pedido_fica_pendente_e_a_mesma_chave_recebe_o_mesmo_pedido(cliente, sessao) -> None:
    m = pedir_cadastro(cliente)
    repetido = _cliente_do_ip(cliente, m.ip).post(f"{BASE}/enrollment", json=m.corpo())
    assert repetido.status_code == 200, repetido.text
    assert repetido.json()["enrollment_id"] == m.pedido_id and repetido.json()["agent_id"] == m.agent_id

    linha = sessao.execute(text("SELECT status, codigo_conferencia, has_tpm, ip, expires_at - created_at"
                                " FROM agent_enrollment_requests WHERE id = :i"), {"i": m.pedido_id}).one()
    assert linha[0] == "pendente" and linha[1] == m.codigo and linha[2] is True and linha[3] == m.ip
    assert linha[4] == timedelta(days=7)
    assert sessao.execute(text("SELECT count(*) FROM agents WHERE id = :a"), {"a": m.agent_id}).scalar_one() == 0
    assert _auditoria(sessao, "agent.cadastro.pedido", m.pedido_id)

    lista = cliente.get("/api/v1/agents/cadastros").json()["cadastros"]
    item = next(c for c in lista if c["id"] == m.pedido_id)
    assert item["codigo_conferencia"] == m.codigo and item["identidade"] == "forte" and item["status"] == "pendente"
    print(f"\npedido: 201 pendente com o código {m.codigo}; a mesma chave de novo recebe o mesmo pedido (200)")


def test_pedido_mal_formado_grande_ou_com_codigo_errado_e_recusado(cliente, sessao) -> None:
    m = Maquina()
    c = _cliente_do_ip(cliente, m.ip)
    assert c.post(f"{BASE}/enrollment", content=b"{}", headers={"content-type": "text/plain"}).status_code == 415
    grande = c.post(f"{BASE}/enrollment", json={**m.corpo(), "machine_name": "x" * 9000})
    assert grande.status_code == 413
    assert c.post(f"{BASE}/enrollment", json=m.corpo(verification_code="AAAAA-AAAAA")).status_code == 422
    assert c.post(f"{BASE}/enrollment", json=m.corpo(verification_code="aaaaa-aaaaa")).status_code == 422
    assert c.post(f"{BASE}/enrollment", json=m.corpo(has_tpm="sim")).status_code == 422
    assert c.post(f"{BASE}/enrollment", json=m.corpo(installation_id="não-é-uuid")).status_code == 422
    assert c.post(f"{BASE}/enrollment", json=m.corpo(machine_name="")).status_code == 422
    rsa_ou_lixo = c.post(f"{BASE}/enrollment", json=m.corpo(public_key="-----BEGIN PUBLIC KEY-----\nxx\n-----END PUBLIC KEY-----"))
    assert rsa_ou_lixo.status_code == 422
    outra_curva = ec.generate_private_key(ec.SECP384R1()).public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    assert c.post(f"{BASE}/enrollment", json=m.corpo(public_key=outra_curva)).status_code == 422
    sessao.expire_all()
    assert sessao.execute(text("SELECT count(*) FROM agent_enrollment_requests WHERE ip = :ip"),
                          {"ip": m.ip}).scalar_one() == 0
    print("\npedido: 415 sem JSON, 413 acima de 8 KB, 422 para código que não bate com a chave, campo ruim e chave fora de P-256")


def test_limite_por_ip_e_teto_de_pendentes(cliente, sessao) -> None:
    from tests.db.test_limites_e_limpeza import _definir_limite

    ip = f"10.99.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"
    for _ in range(5):
        pedir_cadastro(cliente, Maquina(ip=ip))
    sexto = _cliente_do_ip(cliente, ip).post(f"{BASE}/enrollment", json=Maquina(ip=ip).corpo())
    assert sexto.status_code == 429 and "limite" not in sexto.text
    assert any(a["metadados"].get("motivo") == "limite_de_pedidos_por_ip" for a in _auditoria(sessao, "agent.cadastro.pedido_recusado"))

    pendentes = sessao.execute(text("SELECT count(*) FROM agent_enrollment_requests WHERE status = 'pendente'")).scalar_one()
    _definir_limite(sessao, "agent.max_pending", pendentes)
    try:
        cheio = _cliente_do_ip(cliente, "10.250.1.1").post(f"{BASE}/enrollment", json=Maquina().corpo())
        assert cheio.status_code == 429
        assert any(a["metadados"].get("motivo") == "limite_de_pedidos_pendentes"
                   for a in _auditoria(sessao, "agent.cadastro.pedido_recusado"))
    finally:
        _definir_limite(sessao, "agent.max_pending", 20)
        sessao.execute(text("UPDATE agent_enrollment_requests SET status = 'recusado', decided_at = now()"
                            " WHERE status = 'pendente' AND ip = :ip"), {"ip": ip})
        sessao.commit()
    print("\npedido: o 6º do mesmo IP na hora recebe 429; acima do teto de pendentes também (auditado)")


# --------------------------------------------------------------------------- aprovação e recusa


def test_codigo_errado_na_aprovacao_e_aprovacao_liga_o_agent_a_maquina_e_a_fila(cliente, sessao) -> None:
    from modules.dispatch.infrastructure.repositories.sqlalchemy_queue_view import SqlAlchemyQueueReader

    m = pedir_cadastro(cliente, Maquina(tem_tpm=False))
    errado = cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar",
                          json={"codigo_conferencia": "AAAAA-BBBBB", "nova_maquina": {"nome": m.nome}, "tipo": "dedicada"})
    assert errado.status_code == 422, errado.text
    assert _auditoria(sessao, "agent.cadastro.codigo_errado", m.pedido_id)
    sem_tipo = cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar",
                            json={"codigo_conferencia": m.codigo, "nova_maquina": {"nome": m.nome}})
    assert sem_tipo.status_code == 422
    os_dois = cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar",
                           json={"codigo_conferencia": m.codigo, "nova_maquina": {"nome": m.nome}, "maquina_id": "mch_x",
                                 "tipo": "dedicada"})
    assert os_dois.status_code == 422

    # O administrador digita em minúsculas e sem hífen: vale.
    horario = {"dias": [1, 2, 3, 4, 5], "inicio": "07:00", "fim": "19:00"}
    aprovado = aprovar(cliente, m, codigo_conferencia=m.codigo.replace("-", "").lower(), tipo="pc_funcionario",
                       horario_da_pessoa=horario, simultaneas_segundo_plano=3)
    assert aprovado["agent_id"] == m.agent_id and aprovado["forca"] == "fraca" and aprovado["maquina_nova"] is True
    machine_id = aprovado["maquina"]["id"]
    assert aprovado["maquina"]["tipo"] == "pc_funcionario" and aprovado["maquina"]["horario_da_pessoa"] == horario
    assert aprovado["maquina"]["simultaneas_segundo_plano"] == 3

    sessao.expire_all()
    agente = sessao.execute(text("SELECT machine_id, identity_status, identity_strength, key_sha256, enabled"
                                 " FROM agents WHERE id = :a"), {"a": m.agent_id}).one()
    assert agente[0] == machine_id and agente[1] == "aprovada" and agente[2] == "fraca" and agente[3] and agente[4]
    assert sessao.execute(text("SELECT status FROM agent_enrollment_requests WHERE id = :i"),
                          {"i": m.pedido_id}).scalar_one() == "aprovado"
    assert sessao.execute(text("SELECT count(*) FROM agent_configurations WHERE agent_id = :a"),
                          {"a": m.agent_id}).scalar_one() == 1
    assert _auditoria(sessao, "agent.cadastro.aprovado", m.pedido_id)
    # Aprovar de novo o mesmo pedido: já decidido.
    assert cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar",
                        json={"codigo_conferencia": m.codigo, "nova_maquina": {"nome": "outra"}, "tipo": "dedicada"}).status_code == 409

    # A fila enxerga o Agent da máquina (habilitado só com a identidade aprovada).
    lida = next(x for x in SqlAlchemyQueueReader(sessao).maquinas(datetime.now(UTC)) if x.id == machine_id)
    assert [a["id"] for a in lida.agentes] == [m.agent_id] and lida.agentes[0]["habilitado"] is True
    assert lida.capacidade["background"] == 3

    # Em Máquinas, o Agent aparece na máquina.
    listada = next(x for x in cliente.get("/api/v1/maquinas").json()["maquinas"] if x["id"] == machine_id)
    assert listada["agent"]["id"] == m.agent_id and listada["agent"]["identidade"] == "aprovada"
    assert listada["tipo"] == "pc_funcionario"
    print("\naprovação: código errado 422 (auditado); certo (minúsculas, sem hífen) grava machine_id, tipo,"
          " horário e limite; a fila vê o Agent habilitado")


def test_aprovar_numa_maquina_existente_e_as_recusas_da_maquina(cliente, sessao) -> None:
    livre = maquina(sessao, f"LIVRE-{uuid.uuid4().hex[:6]}")
    m = pedir_cadastro(cliente)
    r = cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar",
                     json={"codigo_conferencia": m.codigo, "maquina_id": livre, "tipo": "dedicada"})
    assert r.status_code == 200, r.text
    assert r.json()["maquina"]["id"] == livre and r.json()["maquina_nova"] is False

    outra = pedir_cadastro(cliente)
    ocupada = cliente.post(f"/api/v1/agents/cadastros/{outra.pedido_id}/aprovar",
                           json={"codigo_conferencia": outra.codigo, "maquina_id": livre, "tipo": "dedicada"})
    assert ocupada.status_code == 409, ocupada.text
    inexistente = cliente.post(f"/api/v1/agents/cadastros/{outra.pedido_id}/aprovar",
                               json={"codigo_conferencia": outra.codigo, "maquina_id": "mch_nao_existe", "tipo": "dedicada"})
    assert inexistente.status_code == 422
    nome_da_livre = sessao.execute(text("SELECT name FROM machines WHERE id = :i"), {"i": livre}).scalar_one()
    nome_em_uso = cliente.post(f"/api/v1/agents/cadastros/{outra.pedido_id}/aprovar",
                               json={"codigo_conferencia": outra.codigo, "nova_maquina": {"nome": nome_da_livre},
                                     "tipo": "dedicada"})
    assert nome_em_uso.status_code == 409
    horario_em_dedicada = cliente.post(f"/api/v1/agents/cadastros/{outra.pedido_id}/aprovar", json={
        "codigo_conferencia": outra.codigo, "nova_maquina": {"nome": outra.nome}, "tipo": "dedicada",
        "horario_da_pessoa": {"dias": [1], "inicio": "08:00", "fim": "18:00"}})
    assert horario_em_dedicada.status_code == 422
    sessao.expire_all()
    assert sessao.execute(text("SELECT status FROM agent_enrollment_requests WHERE id = :i"),
                          {"i": outra.pedido_id}).scalar_one() == "pendente"  # nada mudou
    print("\naprovação: máquina existente livre aceita; com Agent 409; inexistente 422; nome repetido 409")


def test_recusa_e_sessao_do_recusado(cliente, sessao) -> None:
    m = pedir_cadastro(cliente)
    r = cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/recusar", json={"motivo": "não é nossa"})
    assert r.status_code == 200 and r.json()["status"] == "recusado"
    assert cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/recusar", json={}).status_code == 409
    assert cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar",
                        json={"codigo_conferencia": m.codigo, "nova_maquina": {"nome": m.nome}, "tipo": "dedicada"}).status_code == 409
    assert cliente.post("/api/v1/agents/cadastros/aer_nao_existe/recusar", json={}).status_code == 404
    assert _auditoria(sessao, "agent.cadastro.recusado", m.pedido_id)

    s = abrir_sessao(cliente, m)
    assert s.status_code == 200 and s.json()["status"] == "refused" and "token" not in s.json()
    assert validate_document("enrollment/v1/session.schema.json", s.json()) is None  # sem machine_id null
    assert m.pedido_id not in [c["id"] for c in cliente.get("/api/v1/agents/cadastros").json()["cadastros"]]
    assert m.pedido_id in [c["id"] for c in cliente.get("/api/v1/agents/cadastros", params={"todos": 1}).json()["cadastros"]]
    # A mesma chave pode pedir de novo depois de recusada (pedido novo, Agent novo).
    novo_pedido = _cliente_do_ip(cliente, m.ip).post(f"{BASE}/enrollment", json=m.corpo())
    assert novo_pedido.status_code == 201 and novo_pedido.json()["agent_id"] != m.agent_id
    print("\nrecusa: auditada; a máquina recebe status refused sem token; a lista com todos=1 mostra")


def test_pedido_vencido_nao_aprova_nem_abre_sessao(cliente, sessao) -> None:
    m = pedir_cadastro(cliente)
    sessao.execute(text("UPDATE agent_enrollment_requests SET expires_at = now() - interval '1 minute' WHERE id = :i"),
                   {"i": m.pedido_id})
    sessao.commit()
    assert desafio(cliente, m, f"agi_{uuid.uuid4().hex[:20]}").status_code == 401
    r = cliente.post(f"/api/v1/agents/cadastros/{m.pedido_id}/aprovar",
                     json={"codigo_conferencia": m.codigo, "nova_maquina": {"nome": m.nome}, "tipo": "dedicada"})
    assert r.status_code == 409
    sessao.expire_all()
    assert sessao.execute(text("SELECT status FROM agent_enrollment_requests WHERE id = :i"),
                          {"i": m.pedido_id}).scalar_one() == "vencido"
    print("\npedido vencido (7 dias): desafio 401, aprovação 409, fica 'vencido'")


# --------------------------------------------------------------------------- desafio e sessão


def test_desafio_e_sessao(cliente, sessao) -> None:
    from modules.fleet.domain.instancia_direta import mensagem_assinada as mensagem_do_direto

    m = pedir_cadastro(cliente)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"

    pendente = abrir_sessao(cliente, m, instancia)
    assert pendente.status_code == 200, pendente.text
    assert pendente.json()["status"] == "pending" and "token" not in pendente.json()
    assert pendente.json()["identity"] == "strong"
    # Sem máquina ainda: o campo não vai (o contrato não aceita machine_id null).
    assert "machine_id" not in pendente.json()
    assert validate_document("enrollment/v1/session.schema.json", pendente.json()) is None

    assert cliente.post(f"{BASE}/session/challenge", json={"agent_id": "agt_naoexiste", "agent_instance_id": instancia}).status_code == 401
    assert cliente.post(f"{BASE}/session/challenge", json={"agent_id": m.agent_id, "agent_instance_id": "com|barra"}).status_code == 422

    aprovar(cliente, m)

    # Assinatura de outra chave: 401 e auditado.
    intrusa = ec.generate_private_key(ec.SECP256R1())
    errada = abrir_sessao(cliente, m, instancia, assinar=lambda msg, _d: base64.b64encode(
        intrusa.sign(msg.encode(), ec.ECDSA(hashes.SHA256()))).decode())
    assert errada.status_code == 401
    assert any(a["metadados"].get("motivo") == "assinatura_invalida" for a in _auditoria(sessao, "agent.sessao.recusada", m.agent_id))

    # A assinatura no formato do modo direto (mesma chave) não vale aqui.
    do_direto = abrir_sessao(cliente, m, instancia, assinar=lambda _msg, d: m.assinar(
        mensagem_do_direto(m.agent_id, d["challenge_id"], d["nonce"]).decode()))
    assert do_direto.status_code == 401

    # Desafio reutilizado: 401.
    d = desafio(cliente, m, instancia).json()
    mensagem = f"portal-automacoes/agent/1|{m.agent_id}|{instancia}|{d['challenge_id']}|{d['nonce']}"
    corpo = {"agent_id": m.agent_id, "agent_instance_id": instancia, "challenge_id": d["challenge_id"],
             "signature": m.assinar(mensagem)}
    primeira = cliente.post(f"{BASE}/session", json=corpo)
    assert primeira.status_code == 200 and primeira.json()["status"] == "approved", primeira.text
    assert cliente.post(f"{BASE}/session", json=corpo).status_code == 401
    # Desafio de uma instância usado por outra: 401 (a instância está na mensagem assinada).
    d2 = desafio(cliente, m, instancia).json()
    outra = f"agi_{uuid.uuid4().hex[:20]}"
    assert cliente.post(f"{BASE}/session", json={
        "agent_id": m.agent_id, "agent_instance_id": outra, "challenge_id": d2["challenge_id"],
        "signature": m.assinar(f"portal-automacoes/agent/1|{m.agent_id}|{outra}|{d2['challenge_id']}|{d2['nonce']}")}).status_code == 401

    aberta = primeira.json()
    assert aberta["token"].startswith("ast_") and aberta["agent_id"] == m.agent_id and aberta["machine_id"]
    validade = datetime.fromisoformat(aberta["expires_at"]) - datetime.now(UTC)
    assert timedelta(minutes=9) < validade <= timedelta(minutes=10)
    sessao.expire_all()
    guardado = sessao.execute(text("SELECT token_hash, agent_instance_id FROM agent_sessions WHERE agent_id = :a"),
                              {"a": m.agent_id}).one()
    assert guardado[0] == hashlib.sha256(aberta["token"].encode()).hexdigest() and guardado[1] == instancia
    assert sessao.execute(text("SELECT count(*) FROM agent_sessions WHERE token_hash = :t"),
                          {"t": aberta["token"]}).scalar_one() == 0  # só o hash
    print("\nsessão: pendente sem token; outra chave 401; assinatura do direto 401; desafio repetido 401;"
          " aprovado recebe ast_ de 10 min (só o hash no banco)")


def test_dependencia_de_autenticacao_do_agent(cliente, sessao) -> None:
    """``agent_autenticado`` (para as rotas HTTPS do Agent): sessão válida de Agent aprovado e ligado."""
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado
    from infrastructure.database import get_session_factory

    m = pedir_cadastro(cliente)
    aprovado = aprovar(cliente, m)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    token = abrir_sessao(cliente, m, instancia).json()["token"]

    app = FastAPI()
    app.dependency_overrides[get_session_factory] = cliente.app.dependency_overrides[get_session_factory]

    @app.get("/quem")
    def quem(agente: AgentAutenticado = Depends(agent_autenticado)) -> dict[str, Any]:
        return {"agent_id": agente.agent_id, "instancia": agente.agent_instance_id, "maquina": agente.machine_id}

    c = TestClient(app)
    ok = c.get("/quem", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200 and ok.json() == {"agent_id": m.agent_id, "instancia": instancia,
                                                   "maquina": aprovado["maquina"]["id"]}
    assert c.get("/quem").status_code == 401
    assert c.get("/quem", headers={"Authorization": "Bearer ast_inventado"}).status_code == 401
    assert c.get("/quem", headers={"Authorization": f"Bearer {token}x"}).status_code == 401

    cliente.post(f"/api/v1/agents/{m.agent_id}/disable", json={"reason": "teste"})
    assert c.get("/quem", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    cliente.post(f"/api/v1/agents/{m.agent_id}/enable")
    assert c.get("/quem", headers={"Authorization": f"Bearer {token}"}).status_code == 200

    sessao.execute(text("UPDATE agent_sessions SET expires_at = now() - interval '1 second' WHERE agent_id = :a"),
                   {"a": m.agent_id})
    sessao.commit()
    assert c.get("/quem", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert any(a["metadados"].get("motivo") == "sessao_vencida" for a in _auditoria(sessao, "agent.sessao.recusada"))
    print("\nautenticação do Agent: 200 com sessão válida; 401 sem, inventada, desligado ou vencida (auditado)")


# --------------------------------------------------------------------------- quarentena e revogar


@contextlib.contextmanager
def _escutar_canal_do_agent(engine):
    """LISTEN de verdade no canal do Agent (o mesmo que o gateway escuta)."""
    import psycopg

    url = engine.url
    with psycopg.connect(host=url.host, port=url.port, user=url.username, password=url.password, dbname=url.database,
                         autocommit=True) as conexao:
        conexao.execute("LISTEN portal_agent")
        recebidos: list[str] = []

        def esperar(agent_id: str, segundos: float = 5.0) -> bool:
            for aviso in conexao.notifies(timeout=segundos):
                recebidos.append(aviso.payload)
                if aviso.payload == agent_id:
                    return True
            return agent_id in recebidos

        yield esperar


def test_quarentena_e_revogar_cortam_a_sessao_e_avisam(cliente, sessao, engine) -> None:
    from gateway.agent_gateway.authentication import autenticar_token
    from gateway.agent_gateway.errors import AuthenticationFailed

    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    token = abrir_sessao(cliente, m, instancia).json()["token"]
    sessao.execute(text("INSERT INTO agent_commands (id, agent_id, command_sequence, message_type, payload, status)"
                        " VALUES (:i, :a, 1, 'agent.diagnostic.request', '{}', 'pending')"),
                   {"i": str(uuid.uuid4()), "a": m.agent_id})
    sessao.commit()
    assert autenticar_token(sessao, token).agent_id == m.agent_id

    with _escutar_canal_do_agent(engine) as esperar:
        r = cliente.post(f"/api/v1/agents/{m.agent_id}/quarentena", json={"motivo": "teste"})
        assert r.status_code == 200 and r.json()["identidade"] == "quarentena", r.text
        assert esperar(m.agent_id), "o gateway não foi avisado da quarentena"
    sessao.expire_all()
    with pytest.raises(AuthenticationFailed):
        autenticar_token(sessao, token)
    assert sessao.execute(text("SELECT count(*) FROM agent_sessions WHERE agent_id = :a AND revoked_at IS NULL"),
                          {"a": m.agent_id}).scalar_one() == 0
    assert sessao.execute(text("SELECT status FROM agent_commands WHERE agent_id = :a"),
                          {"a": m.agent_id}).scalar_one() == "expired"
    em_quarentena = abrir_sessao(cliente, m, instancia)
    assert em_quarentena.status_code == 200 and em_quarentena.json()["status"] == "quarantined" and "token" not in em_quarentena.json()
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/quarentena", json={}).status_code == 409

    # Aprovar de novo: volta a receber sessão.
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/reaprovar").json()["identidade"] == "aprovada"
    novo_token = abrir_sessao(cliente, m, instancia).json()["token"]
    assert autenticar_token(sessao, novo_token).agent_id == m.agent_id

    with _escutar_canal_do_agent(engine) as esperar:
        r = cliente.post(f"/api/v1/agents/{m.agent_id}/revogar", json={"motivo": "máquina devolvida"})
        assert r.status_code == 200 and r.json()["identidade"] == "revogada"
        assert esperar(m.agent_id), "o gateway não foi avisado da revogação"
    sessao.expire_all()
    with pytest.raises(AuthenticationFailed):
        autenticar_token(sessao, novo_token)
    revogado = abrir_sessao(cliente, m, instancia)
    assert revogado.status_code == 200 and revogado.json()["status"] == "revoked" and "token" not in revogado.json()
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/reaprovar").status_code == 409  # revogar é definitivo
    assert cliente.post("/api/v1/agents/agt_nao_existe/revogar", json={}).status_code == 404
    # A chave do revogado não pede cadastro de novo (a máquina gera chave nova).
    assert _cliente_do_ip(cliente, m.ip).post(f"{BASE}/enrollment", json=m.corpo()).status_code == 422
    assert any(a["metadados"].get("motivo") == "chave_de_agent_cadastrado" for a in _auditoria(sessao, "agent.cadastro.pedido_recusado"))
    for acao in ("agent.identidade.quarentena", "agent.identidade.reaprovada", "agent.identidade.revogada"):
        assert _auditoria(sessao, acao, m.agent_id), acao
    print("\nquarentena e revogar: sessões revogadas, comandos vencidos, aviso pg_notify no canal do Agent;"
          " a máquina recebe o status sem token; revogado não volta nem pede de novo com a mesma chave")


def test_apagar_a_maquina_revoga_o_agent_dela_e_avisa(cliente, sessao, engine) -> None:
    """Não existe Agent aprovado sem máquina: apagar a máquina (com confirmação) revoga o Agent."""
    from gateway.agent_gateway.authentication import autenticar_token
    from gateway.agent_gateway.errors import AuthenticationFailed

    m = pedir_cadastro(cliente)
    maquina = aprovar(cliente, m)["maquina"]["id"]
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    token = abrir_sessao(cliente, m, instancia).json()["token"]
    assert cliente.delete(f"/api/v1/maquinas/{maquina}").status_code == 409  # pede confirmação: tem Agent

    with _escutar_canal_do_agent(engine) as esperar:
        r = cliente.delete(f"/api/v1/maquinas/{maquina}", params={"confirmar": "true"})
        assert r.status_code == 200 and r.json()["agents_revogados"] == 1, r.text
        assert esperar(m.agent_id), "o gateway não foi avisado da revogação"
    sessao.expire_all()
    with pytest.raises(AuthenticationFailed):
        autenticar_token(sessao, token)
    estado = sessao.execute(text("SELECT identity_status, identity_reason, machine_id FROM agents WHERE id = :a"),
                            {"a": m.agent_id}).one()
    assert tuple(estado) == ("revogada", "maquina_apagada", None)
    revogado = abrir_sessao(cliente, m, instancia).json()
    assert revogado["status"] == "revoked" and "token" not in revogado and "machine_id" not in revogado
    assert _auditoria(sessao, "agent.identidade.revogada", m.agent_id)


def test_detalhe_do_agent_mostra_a_maquina_e_quando_foi_aprovado(cliente, sessao) -> None:
    m = pedir_cadastro(cliente)
    nome = aprovar(cliente, m)["maquina"]["nome"]
    identidade = cliente.get(f"/api/v1/agents/{m.agent_id}").json()["identidade"]
    assert identidade["maquina_nome"] == nome and identidade["aprovado_em"]
    assert identidade["revogado_em"] is None and identidade["motivo"] is None
    cliente.post(f"/api/v1/agents/{m.agent_id}/quarentena", json={"motivo": "PC em manutenção"})
    identidade = cliente.get(f"/api/v1/agents/{m.agent_id}").json()["identidade"]
    assert identidade["em_quarentena_desde"] and identidade["motivo"] == "PC em manutenção"
    config = cliente.get("/api/v1/workers/installer-config").json()
    assert config["central_api_url"] == f"{config['portal_url']}/api" and not config["portal_url"].endswith("/")


def test_desligar_avisa_o_gateway(cliente, sessao, engine) -> None:
    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    with _escutar_canal_do_agent(engine) as esperar:
        assert cliente.post(f"/api/v1/agents/{m.agent_id}/disable", json={"reason": "teste"}).status_code == 200
        assert esperar(m.agent_id)


def test_conexao_aberta_cai_quando_a_identidade_muda_ou_a_sessao_vence(cliente, sessao) -> None:
    """O que a vigia da conexão do gateway consulta a cada aviso (o corte de ponta a ponta é do pacote E)."""
    from modules.fleet.application.use_cases.cadastro_agent import ConferirConexaoAberta
    from modules.fleet.infrastructure.repositories.sqlalchemy_agent_cadastro import SqlAlchemyAgentCadastroStore

    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    abrir_sessao(cliente, m, instancia)
    sessao.expire_all()
    primeira = sessao.execute(text("SELECT id FROM agent_sessions WHERE agent_id = :a"), {"a": m.agent_id}).scalar_one()

    def conferir(sessao_id: str, quando: datetime | None = None):
        sessao.expire_all()
        return ConferirConexaoAberta(SqlAlchemyAgentCadastroStore(sessao)).execute(
            agent_id=m.agent_id, agent_instance_id=instancia, sessao_id=sessao_id, agora=quando or datetime.now(UTC))

    assert conferir(primeira) == (primeira, None)
    # Vence sem sucessora: 4010. Com uma sessão nova da mesma instância, segue com ela.
    depois = datetime.now(UTC) + timedelta(minutes=11)
    assert conferir(primeira, depois)[1].codigo == 4010 and conferir(primeira, depois)[1].motivo == "session_expired"
    sessao.execute(text("UPDATE agent_sessions SET expires_at = now() - interval '1 second' WHERE id = :i"), {"i": primeira})
    sessao.commit()
    abrir_sessao(cliente, m, instancia)
    segue, corte = conferir(primeira)
    assert corte is None and segue != primeira
    cliente.post(f"/api/v1/agents/{m.agent_id}/quarentena", json={})
    assert conferir(segue)[1].motivo == "quarantined" and conferir(segue)[1].codigo == 4001
    cliente.post(f"/api/v1/agents/{m.agent_id}/revogar", json={})
    assert conferir(segue)[1].motivo == "revoked"
    print("\nconexão aberta: segue com sessão nova da mesma instância; cai com 4010 sem sucessora e 4001 em quarentena/revogado")


def test_agent_revogado_pode_ser_apagado_da_tela_e_a_chave_continua_recusada(cliente, sessao) -> None:
    m = pedir_cadastro(cliente)
    aprovado = aprovar(cliente, m)
    machine_id = aprovado["maquina"]["id"]
    # Aprovado (ou em quarentena) não se apaga: revoga antes.
    recusa = cliente.delete(f"/api/v1/agents/{m.agent_id}")
    assert recusa.status_code == 409 and "revogado" in recusa.text
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/revogar", json={}).status_code == 200

    r = cliente.delete(f"/api/v1/agents/{m.agent_id}")
    assert r.status_code == 200 and r.json() == {"agent_id": m.agent_id, "apagado": True}
    assert m.agent_id not in {a["id"] for a in cliente.get("/api/v1/agents").json()}
    assert cliente.get(f"/api/v1/agents/{m.agent_id}").status_code == 404
    maquina = next(x for x in cliente.get("/api/v1/maquinas").json()["maquinas"] if x["id"] == machine_id)
    assert maquina["agent"] is None
    assert cliente.delete(f"/api/v1/agents/{m.agent_id}").status_code == 404  # já apagado
    assert cliente.delete("/api/v1/agents/agt_nao_existe").status_code == 404

    # A linha fica: a mesma chave não volta com um cadastro novo, e a auditoria guarda quem apagou.
    sessao.expire_all()
    assert sessao.execute(text("SELECT identity_status FROM agents WHERE id = :i"), {"i": m.agent_id}).scalar_one() == "revogada"
    assert _cliente_do_ip(cliente, m.ip).post(f"{BASE}/enrollment", json=m.corpo()).status_code == 422
    assert _auditoria(sessao, "agent.apagado", m.agent_id)


def test_desabilitado_recebe_403_sem_token_e_volta_ao_habilitar(cliente, sessao) -> None:
    """Desabilitar não entrega sessão (antes a sessão saía e a conexão era recusada logo depois: laço de 1 s)."""
    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/disable", json={"reason": "teste"}).status_code == 200
    r = abrir_sessao(cliente, m)
    assert r.status_code == 403 and r.json() == {"erro": "Agent desabilitado no Portal", "codigo": "AGENT_DISABLED"}
    sessao.expire_all()
    assert sessao.execute(text("SELECT count(*) FROM agent_sessions WHERE agent_id = :a"), {"a": m.agent_id}).scalar_one() == 0
    assert cliente.post(f"/api/v1/agents/{m.agent_id}/enable").status_code == 200
    ok = abrir_sessao(cliente, m)
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and ok.json()["token"].startswith("ast_")
    print("\ndesabilitado: 403 AGENT_DISABLED sem token; habilitado: sessão de novo")


def test_cadastro_de_novo_depois_de_revogar_sugere_a_mesma_maquina(cliente, sessao) -> None:
    """A janela da máquina pede outro cadastro (chave nova, mesma instalação). O pedido traz a máquina do Agent
    revogado e a aprovação nela funciona: um Agent revogado não ocupa a máquina."""
    instalacao = str(uuid.uuid4())
    antes = Maquina()
    r = _cliente_do_ip(cliente, antes.ip).post(f"{BASE}/enrollment", json=antes.corpo(installation_id=instalacao))
    assert r.status_code == 201, r.text
    antes.pedido_id, antes.agent_id = r.json()["enrollment_id"], r.json()["agent_id"]
    maquina = aprovar(cliente, antes)["maquina"]
    assert cliente.post(f"/api/v1/agents/{antes.agent_id}/revogar", json={}).status_code == 200

    de_novo = Maquina(nome=antes.nome, ip=antes.ip)  # chave nova, mesma instalação
    r = _cliente_do_ip(cliente, de_novo.ip).post(f"{BASE}/enrollment", json=de_novo.corpo(installation_id=instalacao))
    assert r.status_code == 201, r.text
    de_novo.pedido_id, de_novo.agent_id = r.json()["enrollment_id"], r.json()["agent_id"]
    assert de_novo.agent_id != antes.agent_id
    pedidos = {c["id"]: c for c in cliente.get("/api/v1/agents/cadastros").json()["cadastros"]}
    assert pedidos[de_novo.pedido_id]["maquina_anterior"] == {"id": maquina["id"], "nome": maquina["nome"]}

    # Outra instalação não herda a sugestão.
    outra = pedir_cadastro(cliente)
    pedidos = {c["id"]: c for c in cliente.get("/api/v1/agents/cadastros").json()["cadastros"]}
    assert pedidos[outra.pedido_id]["maquina_anterior"] is None

    aprovado = aprovar(cliente, de_novo, nova_maquina=None, maquina_id=maquina["id"])
    assert aprovado["maquina"]["id"] == maquina["id"] and aprovado["maquina_nova"] is False
    assert abrir_sessao(cliente, de_novo).json()["status"] == "approved"
    print("\ncadastro de novo: chave nova, mesma instalação; o pedido sugere a máquina do revogado e aprova nela")


def test_mesma_identidade_em_duas_maquinas_vai_para_quarentena(cliente, sessao) -> None:
    m = pedir_cadastro(cliente, Maquina(tem_tpm=False))
    aprovar(cliente, m)
    a, b = f"agi_a{uuid.uuid4().hex[:18]}", f"agi_b{uuid.uuid4().hex[:18]}"
    assert abrir_sessao(cliente, m, a).json()["status"] == "approved"
    assert abrir_sessao(cliente, m, a).json()["status"] == "approved"  # renovar a mesma instância é normal
    assert abrir_sessao(cliente, m, b).json()["status"] == "approved"  # outra partida do Agent também
    volta = abrir_sessao(cliente, m, a)  # A voltou depois de B: duas máquinas com a mesma chave
    assert volta.status_code == 200 and volta.json()["status"] == "quarantined" and "token" not in volta.json()
    sessao.expire_all()
    assert sessao.execute(text("SELECT identity_status, identity_reason FROM agents WHERE id = :a"),
                          {"a": m.agent_id}).one() == ("quarentena", "identidade_duplicada")
    duplicada = _auditoria(sessao, "agent.identidade.duplicada", m.agent_id)
    assert duplicada and duplicada[0]["metadados"]["instancia"] == a and b in duplicada[0]["metadados"]["outras_instancias"]
    print("\nidentidade duplicada: A→B→A em 30 min põe o Agent em quarentena (auditado)")


def test_hostname_diferente_na_identidade_fraca_so_registra(cliente, sessao) -> None:
    from modules.fleet.application.use_cases.cadastro_agent import RegistrarHostnameDaConexao
    from modules.fleet.infrastructure.repositories.sqlalchemy_agent_cadastro import SqlAlchemyAgentCadastroStore
    from modules.governance.infrastructure.repositories import SqlAlchemyAuditEventRepository

    fraca, forte = pedir_cadastro(cliente, Maquina(tem_tpm=False)), pedir_cadastro(cliente)
    aprovar(cliente, fraca)
    aprovar(cliente, forte)
    caso = RegistrarHostnameDaConexao(SqlAlchemyAgentCadastroStore(sessao), SqlAlchemyAuditEventRepository(sessao), sessao)
    agora = datetime.now(UTC)
    assert caso.execute(fraca.agent_id, fraca.nome.upper(), agora=agora) is False  # mesmo nome
    assert caso.execute(fraca.agent_id, "outro-pc", agora=agora) is True
    assert caso.execute(forte.agent_id, "outro-pc", agora=agora) is False  # forte: o TPM já prende a chave
    assert _auditoria(sessao, "agent.identidade.hostname_diferente", fraca.agent_id)
    sessao.expire_all()
    assert sessao.execute(text("SELECT identity_status FROM agents WHERE id = :a"), {"a": fraca.agent_id}).scalar_one() == "aprovada"


# --------------------------------------------------------------------------- WebSocket (em processo)


def _receber(ws, segundos: float = 15.0) -> dict[str, Any]:
    """``receive`` do TestClient não tem prazo: espera numa thread para o teste não travar."""
    caixa: dict[str, Any] = {}

    def ler() -> None:
        try:
            caixa["mensagem"] = ws.receive()
        except Exception as exc:  # noqa: BLE001
            caixa["erro"] = exc

    t = threading.Thread(target=ler, daemon=True)
    t.start()
    t.join(segundos)
    assert not t.is_alive(), f"nada chegou em {segundos}s"
    if "erro" in caixa:
        raise caixa["erro"]
    return caixa["mensagem"]


def test_websocket_autentica_antes_de_abrir_e_cai_na_quarentena(cliente, sessao, engine, monkeypatch) -> None:
    import json

    from sqlalchemy.orm import sessionmaker
    from starlette.websockets import WebSocketDisconnect

    import gateway.agent_gateway.endpoint as endpoint

    monkeypatch.setattr(endpoint, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    m = pedir_cadastro(cliente)
    aprovar(cliente, m)
    instancia = f"agi_{uuid.uuid4().hex[:20]}"
    token = abrir_sessao(cliente, m, instancia).json()["token"]
    url = f"{BASE}/connect"

    for cabecalho in ({}, {"Authorization": "Bearer ast_inventado"}):
        with pytest.raises(WebSocketDisconnect):
            with cliente.websocket_connect(url, headers=cabecalho):
                pass

    def connect(agent_id: str, agent_instance_id: str) -> dict[str, Any]:
        return {"protocol_version": "1.0", "message_id": f"msg_{uuid.uuid4().hex}", "message_type": "agent.connect",
                "sent_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"), "agent_id": agent_id,
                "agent_instance_id": agent_instance_id,
                "payload": {"agent_version": "0.1.0", "supported_protocol_versions": ["1.0"],
                            "started_at": datetime.now(UTC).isoformat(), "machine_name": m.nome, "hostname": m.nome.lower()}}

    # Instância diferente da sessão: recusa e fecha.
    with cliente.websocket_connect(url, headers={"Authorization": f"Bearer {token}"}) as ws:
        ws.send_json(connect(m.agent_id, f"agi_{uuid.uuid4().hex[:20]}"))
        erro = json.loads(_receber(ws)["text"])
        assert erro["message_type"] == "portal.error" and erro["payload"]["code"] == "IDENTITY_MISMATCH"
        assert _receber(ws)["code"] == 1008

    with cliente.websocket_connect(url, headers={"Authorization": f"Bearer {token}"}) as ws:
        ws.send_json(connect(m.agent_id, instancia))
        conectado = json.loads(_receber(ws)["text"])
        assert conectado["message_type"] == "agent.connected", conectado
        inicio = datetime.now(UTC)
        assert cliente.post(f"/api/v1/agents/{m.agent_id}/quarentena", json={}).status_code == 200
        while True:
            mensagem = _receber(ws)
            if mensagem.get("type") == "websocket.close":
                raise AssertionError(f"fechou sem portal.disconnect: {mensagem}")
            corpo = json.loads(mensagem["text"])
            if corpo["message_type"] == "portal.disconnect":
                break
        assert corpo["payload"] == {"reason": "quarantined"}
        fechamento = _receber(ws)
        assert fechamento["type"] == "websocket.close" and fechamento["code"] == 4001
        demorou = (datetime.now(UTC) - inicio).total_seconds()
        assert demorou < 6, demorou
    print(f"\nWebSocket: sem sessão não abre; instância trocada 1008; quarentena derruba em {demorou:.1f}s"
          " com portal.disconnect quarantined e 4001")


# --------------------------------------------------------------------------- máquinas


def test_maquina_com_tipo_horario_e_limite(cliente, sessao) -> None:
    nome = f"PC-{uuid.uuid4().hex[:6]}"
    criada = cliente.post("/api/v1/maquinas", json={"nome": nome})
    assert criada.status_code == 201 and criada.json()["tipo"] == "dedicada"
    assert criada.json()["simultaneas_segundo_plano"] == 2
    mid = criada.json()["id"]
    pc = cliente.post("/api/v1/maquinas", json={"nome": f"{nome}-pc", "tipo": "pc_funcionario",
                                               "horario_da_pessoa": {"dias": [5, 1], "inicio": "08:00", "fim": "18:00"}})
    assert pc.status_code == 201 and pc.json()["horario_da_pessoa"] == {"dias": [1, 5], "inicio": "08:00", "fim": "18:00"}
    assert cliente.post("/api/v1/maquinas", json={"nome": f"{nome}-x", "tipo": "servidor"}).status_code == 422

    r = cliente.patch(f"/api/v1/maquinas/{mid}", json={"tipo": "pc_funcionario", "simultaneas_segundo_plano": 4,
                                                      "horario_da_pessoa": {"dias": [1, 2, 3, 4, 5], "inicio": "07:00", "fim": "19:00"}})
    assert r.status_code == 200 and r.json()["tipo"] == "pc_funcionario" and r.json()["simultaneas_segundo_plano"] == 4
    assert r.json()["capacidade"]["background"] == 4 and r.json()["capacidade"]["interactive"] == 1
    voltou = cliente.patch(f"/api/v1/maquinas/{mid}", json={"tipo": "dedicada"})
    assert voltou.json()["tipo"] == "dedicada" and voltou.json()["horario_da_pessoa"] is None
    for ruim in ({"simultaneas_segundo_plano": 0}, {"simultaneas_segundo_plano": True},
                 {"horario_da_pessoa": {"dias": [1], "inicio": "08:00", "fim": "18:00"}},
                 {"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [8], "inicio": "08:00", "fim": "18:00"}},
                 {"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [1], "inicio": "8h", "fim": "18:00"}},
                 {"nome": "x"}):
        assert cliente.patch(f"/api/v1/maquinas/{mid}", json=ruim).status_code == 422, ruim
    assert cliente.patch(f"/api/v1/maquinas/{mid}", json={"nome": f"{nome}-pc"}).status_code == 409
    assert cliente.patch(f"/api/v1/maquinas/{mid}", json={"nome": f"{nome}-novo"}).json()["nome"] == f"{nome}-novo"
    assert cliente.patch("/api/v1/maquinas/mch_nao_existe", json={"tipo": "dedicada"}).status_code == 404
    listada = next(x for x in cliente.get("/api/v1/maquinas").json()["maquinas"] if x["id"] == mid)
    assert listada["tipo"] == "dedicada" and listada["agent"] is None and listada["simultaneas_segundo_plano"] == 4
    assert _auditoria(sessao, "maquina.alterada", mid)
    print("\nmáquina: tipo (padrão dedicada), horário só no PC de funcionário, limite em segundo plano; PATCH auditado")


def test_agents_de_antes_ficam_revogados(sessao) -> None:
    """Sem cadastro novo a identidade é revogada (falha fechada): os Agents antigos viram histórico."""
    agent_id = novo("agt")
    sessao.execute(text("INSERT INTO agents (id, name, hostname, connectivity_status, administrative_status,"
                        " health_status, occupancy_status) VALUES (:i, :i, 'velho', 'online', 'enabled', 'healthy', 'idle')"),
                   {"i": agent_id})
    sessao.commit()
    assert sessao.execute(text("SELECT identity_status FROM agents WHERE id = :i"), {"i": agent_id}).scalar_one() == "revogada"
    for tabela in ("agent_credentials", "agent_registration_tokens"):
        assert sessao.execute(text("SELECT to_regclass(:t)"), {"t": tabela}).scalar_one() is None, tabela


# --------------------------------------------------------------------------- rotas e permissões

# Toda rota /api/v1/agents e a permissão que ela exige. Rota nova fora desta tabela falha o teste.
PERMISSOES_DAS_ROTAS = {
    ("GET", "/api/v1/agents"): ("agent.read", "runtime.read"),
    ("GET", "/api/v1/agents/cadastros"): ("maquinas.gerenciar",),
    ("GET", "/api/v1/agents/instalador"): ("maquinas.gerenciar", "agent.read"),
    ("GET", "/api/v1/agents/instalador/arquivo"): ("maquinas.gerenciar", "agent.read"),
    ("GET", "/api/v1/agents/versoes"): ("maquinas.gerenciar", "agent.read"),
    ("POST", "/api/v1/agents/versoes/{versao}/pausar"): ("maquinas.gerenciar",),
    ("POST", "/api/v1/agents/versoes/{versao}/retomar"): ("maquinas.gerenciar",),
    ("POST", "/api/v1/agents/versoes/{versao}/promover"): ("maquinas.gerenciar",),
    ("POST", "/api/v1/agents/cadastros/{pedido_id}/aprovar"): ("maquinas.gerenciar",),
    ("POST", "/api/v1/agents/cadastros/{pedido_id}/recusar"): ("maquinas.gerenciar",),
    ("POST", "/api/v1/agents/{agent_id}/quarentena"): ("maquinas.gerenciar",),
    ("POST", "/api/v1/agents/{agent_id}/revogar"): ("maquinas.gerenciar",),
    ("POST", "/api/v1/agents/{agent_id}/reaprovar"): ("maquinas.gerenciar",),
    ("DELETE", "/api/v1/agents/{agent_id}"): ("maquinas.gerenciar",),
    ("GET", "/api/v1/agents/{agent_id}"): ("agent.read",),
    ("GET", "/api/v1/agents/{agent_id}/instances"): ("agent.read",),
    ("GET", "/api/v1/agents/{agent_id}/capabilities"): ("agent.read",),
    ("GET", "/api/v1/agents/{agent_id}/capacity"): ("agent.read",),
    ("GET", "/api/v1/agents/{agent_id}/history"): ("agent.read",),
    ("PATCH", "/api/v1/agents/{agent_id}"): ("agent.manage",),
    ("POST", "/api/v1/agents/{agent_id}/enable"): ("agent.manage",),
    ("POST", "/api/v1/agents/{agent_id}/drain"): ("agent.manage",),
    ("POST", "/api/v1/agents/{agent_id}/resume"): ("agent.manage",),
    ("POST", "/api/v1/agents/{agent_id}/maintenance"): ("agent.manage",),
    ("POST", "/api/v1/agents/{agent_id}/disable"): ("agent.disable",),
    ("POST", "/api/v1/agents/{agent_id}/diagnostics"): ("agent.diagnose",),
    ("POST", "/api/v1/agents/{agent_id}/capabilities/refresh"): ("agent.diagnose",),
    ("POST", "/api/v1/agents/{agent_id}/update"): ("agent.update",),
}


def _rotas_de_agents(app) -> set[tuple[str, str]]:
    return {(metodo, rota.path) for rota in app.routes if rota.path.startswith("/api/v1/agents")
            for metodo in (getattr(rota, "methods", None) or ())}


def test_toda_rota_de_agents_esta_na_tabela_de_permissoes(cliente) -> None:
    assert _rotas_de_agents(cliente.app) == set(PERMISSOES_DAS_ROTAS)
    # As leituras com caminho fixo vêm antes de GET /agents/{agent_id} (senão "cadastros" vira um id).
    caminhos = [r.path for r in cliente.app.routes if "GET" in (getattr(r, "methods", None) or ())]
    for fixa in ("/api/v1/agents/cadastros", "/api/v1/agents/instalador", "/api/v1/agents/versoes"):
        assert caminhos.index(fixa) < caminhos.index("/api/v1/agents/{agent_id}"), fixa


@pytest.mark.parametrize("rota", sorted(PERMISSOES_DAS_ROTAS))
def test_rotas_de_agents_recusam_quem_nao_tem_permissao(cliente, sessao, rota) -> None:
    from tests.db.test_papeis import _com_papel
    from tests.db.test_times_e_maquinas import com_login

    metodo, caminho = rota
    papel = sessao.execute(text("INSERT INTO roles (name, slug, description, status, is_system, funcionalidades)"
                                " VALUES (:n, :s, 'teste', 'active', false, CAST(:f AS jsonb)) RETURNING id"),
                           {"n": f"Só histórico {uuid.uuid4().hex[:6]}", "s": f"so-historico-{uuid.uuid4().hex[:6]}",
                            "f": '{"historico": "ver"}'}).scalar_one()
    sessao.commit()
    _, email = _com_papel(sessao, papel)
    url = caminho.replace("{agent_id}", "agt_qualquer").replace("{pedido_id}", "aer_qualquer").replace("{versao}", "0.0.1")
    with com_login(cliente, email) as cab:
        r = cliente.request(metodo, url, headers=cab, json={})
    assert r.status_code == 403, (rota, r.status_code, r.text)


def test_rotas_com_a_permissao_certa_passam(cliente, sessao) -> None:
    from tests.db.test_papeis import _com_papel
    from tests.db.test_times_e_maquinas import com_login

    def papel(funcionalidades: str) -> str:
        pid = sessao.execute(text("INSERT INTO roles (name, slug, description, status, is_system, funcionalidades)"
                                  " VALUES (:n, :s, 'teste', 'active', false, CAST(:f AS jsonb)) RETURNING id"),
                             {"n": f"P {uuid.uuid4().hex[:6]}", "s": f"p-{uuid.uuid4().hex[:6]}", "f": funcionalidades}).scalar_one()
        sessao.commit()
        return _com_papel(sessao, pid)[1]

    so_runtimes, ve_agents, ve_maquinas = papel('{"runtimes": "ver"}'), papel('{"agents": "ver"}'), papel('{"maquinas": "gerenciar"}')
    with com_login(cliente, so_runtimes) as cab:
        assert cliente.get("/api/v1/agents", headers=cab).status_code == 200  # a tela Runtimes continua
        assert cliente.get("/api/v1/agents/agt_x", headers=cab).status_code == 403
    with com_login(cliente, ve_agents) as cab:
        assert cliente.get("/api/v1/agents", headers=cab).status_code == 200
        assert cliente.get("/api/v1/agents/versoes", headers=cab).status_code == 200  # vê as versões, não muda
        assert cliente.post("/api/v1/agents/versoes/0.0.1/promover", headers=cab).status_code == 403
        assert cliente.get("/api/v1/agents/agt_nao_existe", headers=cab).status_code == 404
        assert cliente.post("/api/v1/agents/agt_x/enable", headers=cab).status_code == 403
        assert cliente.get("/api/v1/agents/cadastros", headers=cab).status_code == 403
    with com_login(cliente, ve_maquinas) as cab:
        assert cliente.get("/api/v1/agents/cadastros", headers=cab).status_code == 200
        assert cliente.post("/api/v1/agents/agt_nao_existe/quarentena", headers=cab, json={}).status_code == 404


@pytest.mark.parametrize("metodo,caminho", [
    ("POST", "/api/v1/agents/registration-tokens"),
    ("POST", "/api/v1/agents/registration-tokens/art_x/revoke"),
    ("POST", "/api/v1/agents/register"),
    ("POST", "/api/v1/agents:register"),
    ("POST", "/api/v1/agents/agt_x/heartbeat"),
    ("POST", "/api/v1/agents/agt_x/events:batch"),
    ("POST", "/api/v1/agents/agt_x/instances"),
    ("POST", "/api/v1/agents/agt_x/credentials/rotate"),
    ("POST", "/api/v1/agents/agt_x/credentials/revoke"),
    ("POST", "/api/v1/workers"),
    ("PUT", "/api/v1/workers/1"),
])
def test_registro_antigo_nao_existe_mais(cliente, metodo, caminho) -> None:
    assert cliente.request(metodo, caminho, json={}).status_code in (404, 405)


def test_websocket_antigo_nao_existe_mais(cliente) -> None:
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with cliente.websocket_connect("/api/v1/agents/ws"):
            pass
