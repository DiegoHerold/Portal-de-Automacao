"""O instalador do Agent vem no projeto (30/11/2026): ``agent/instalador/PortalBiasonSetup.exe`` e o
``instalador.json`` ao lado. O Portal só oferece para baixar, a quem gerencia Máquinas ou vê Agents, e confere o
SHA-256 antes. Aqui a pasta é temporária (``AGENT_INSTALADOR_DIR``), nunca a do repositório."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from sqlalchemy import text

from tests.db.test_login_com_codigo import _sem_usuario_injetado

SENHA = "Senha-de-teste-1"
SETUP = b"MZ" + bytes(0x3A) + (0x80).to_bytes(4, "little") + bytes(0x40) + b"PE\0\0" + b"instalador de teste"


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    from infrastructure.config import get_settings

    monkeypatch.setenv("AGENT_INSTALADOR_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def _montar(pasta, conteudo: bytes = SETUP, **mudar) -> None:
    """O que o montar.ps1 -ParaOProjeto deixa na pasta."""
    (pasta / "PortalBiasonSetup.exe").write_bytes(conteudo)
    descricao = {"versao": "0.1.1", "sha256": hashlib.sha256(conteudo).hexdigest(), "tamanho_bytes": len(conteudo),
                 "portal_url": "https://portaldeautomacoes.intranet.biason.net", "montado_em": "2026-11-30T15:00:00Z", **mudar}
    (pasta / "instalador.json").write_text(json.dumps(descricao), encoding="utf-8")


def _pessoa(cliente, sessao, funcionalidades: str) -> dict[str, str]:
    from modules.access.infrastructure.hashing.passwords import PasslibPasswordHasher

    sufixo = uuid.uuid4().hex[:8]
    papel = sessao.execute(text("INSERT INTO roles (name, slug, description, status, is_system, funcionalidades)"
                                " VALUES (:n, :s, 'teste', 'active', false, CAST(:f AS jsonb)) RETURNING id"),
                           {"n": f"Papel {sufixo}", "s": f"papel-{sufixo}", "f": funcionalidades}).scalar_one()
    email = f"{sufixo}@teste.invalid"
    sessao.execute(text("INSERT INTO users (name, email, password_hash, role_id, status, is_active)"
                        " VALUES (:n, :e, :h, :r, 'active', true)"),
                   {"n": f"Pessoa {sufixo}", "e": email, "h": PasslibPasswordHasher().hash(SENHA), "r": papel})
    sessao.commit()
    resposta = cliente.post("/api/v1/auth/login", json={"email": email, "password": SENHA})
    assert resposta.status_code == 200, resposta.text
    return {"Authorization": f"Bearer {resposta.json()['access_token']}"}


def test_o_portal_oferece_o_instalador_do_projeto_e_confere_antes_de_entregar(cliente, sessao, pasta) -> None:
    with _sem_usuario_injetado(cliente):
        maquinas = _pessoa(cliente, sessao, '{"maquinas": "gerenciar"}')
        so_agents = _pessoa(cliente, sessao, '{"agents": "ver"}')
        historico = _pessoa(cliente, sessao, '{"historico": "ver"}')

        # Projeto sem instalador: a tela diz que não há; baixar dá 404.
        vazio = cliente.get("/api/v1/agents/instalador", headers=maquinas)
        assert vazio.status_code == 200 and vazio.json() == {"disponivel": False, "atual": None}
        assert cliente.get("/api/v1/agents/instalador/arquivo", headers=maquinas).status_code == 404

        _montar(pasta)
        info = cliente.get("/api/v1/agents/instalador", headers=so_agents).json()
        assert info["disponivel"] is True
        assert info["atual"]["versao"] == "0.1.1" and info["atual"]["arquivo"] == "PortalBiasonSetup-0.1.1.exe"
        assert info["atual"]["portal_url"] == "https://portaldeautomacoes.intranet.biason.net"
        baixado = cliente.get("/api/v1/agents/instalador/arquivo", headers=maquinas)
        assert baixado.status_code == 200 and baixado.content == SETUP
        assert "PortalBiasonSetup-0.1.1.exe" in baixado.headers["content-disposition"]

        # Sem a tela: nem vê nem baixa.
        assert cliente.get("/api/v1/agents/instalador", headers=historico).status_code == 403
        assert cliente.get("/api/v1/agents/instalador/arquivo", headers=historico).status_code == 403

        # Arquivo trocado (mesmo tamanho, outro conteúdo): não entrega.
        (pasta / "PortalBiasonSetup.exe").write_bytes(SETUP[:-1] + b"X")
        trocado = cliente.get("/api/v1/agents/instalador/arquivo", headers=maquinas)
        assert trocado.status_code == 409 and "SHA-256" in trocado.text

        # Descrição que não confere com o arquivo, ou que aponta para http: como se não houvesse instalador.
        _montar(pasta, tamanho_bytes=len(SETUP) + 1)
        assert cliente.get("/api/v1/agents/instalador", headers=maquinas).json()["disponivel"] is False
        _montar(pasta, portal_url="http://portal.sem.tls")
        assert cliente.get("/api/v1/agents/instalador", headers=maquinas).json()["disponivel"] is False

    sessao.expire_all()
    baixados = sessao.execute(text("SELECT count(*) FROM audit_events WHERE action = 'agent.instalador.baixado'"
                                   " AND metadata->>'sha256' = :s"), {"s": hashlib.sha256(SETUP).hexdigest()}).scalar()
    assert baixados >= 1
