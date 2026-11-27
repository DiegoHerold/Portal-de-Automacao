"""O Agent simulado (``tools/agent_simulado``) contra os vetores do contrato e as regras dele, sem banco.

Ele é a referência para comparar o Agent .NET na Fase 3: as fórmulas têm de bater com
``contracts/enrollment/v1/test-vectors.json`` e a assinatura tem de valer no Portal.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from modules.fleet.infrastructure.assinatura import assinatura_confere
from modules.shared.infrastructure.contracts import CONTRACTS_ROOT
from tools.agent_simulado import (
    AgentSimulado,
    ContractViolation,
    Identidade,
    UrlDeOutraOrigem,
    codigo_de_conferencia,
    mensagem_do_desafio,
    nova_instancia,
)
from tools.agent_simulado.conexao import PortalHttps, contexto_tls

SDK = Path(__file__).resolve().parents[3] / "sdk" / "python"
VETORES = json.loads((CONTRACTS_ROOT / "enrollment" / "v1" / "test-vectors.json").read_text(encoding="utf-8"))


def _ca_de_teste(pasta: Path) -> Path:
    if str(SDK) not in sys.path:
        sys.path.insert(0, str(SDK))
    from simuladores import certificados

    return certificados.gerar(pasta, "localhost")[0]


@pytest.mark.parametrize("vetor", VETORES["codigo_de_conferencia"]["vetores"], ids=lambda v: v["descricao"])
def test_codigo_de_conferencia_dos_vetores(vetor) -> None:
    assert codigo_de_conferencia(vetor["public_key_pem"]) == vetor["codigo"]


@pytest.mark.parametrize("vetor", VETORES["mensagem_assinada"]["vetores"], ids=lambda v: v["descricao"])
def test_mensagem_do_desafio_dos_vetores(vetor) -> None:
    assert mensagem_do_desafio(vetor["agent_id"], vetor["agent_instance_id"], vetor["challenge_id"],
                               vetor["nonce"]) == vetor["mensagem"]


def test_assinatura_do_simulado_vale_no_portal_e_so_para_a_mensagem_dela() -> None:
    identidade = Identidade()
    mensagem = mensagem_do_desafio("agt_simulado", nova_instancia(), "chl_1", "nonce")
    assinatura = identidade.assinar(mensagem)
    assert assinatura_confere(identidade.pem_publica, mensagem.encode(), assinatura)
    assert not assinatura_confere(identidade.pem_publica, (mensagem + "x").encode(), assinatura)
    assert not assinatura_confere(Identidade().pem_publica, mensagem.encode(), assinatura)


def test_so_https_com_a_ca_fixada_e_nenhuma_url_de_outra_origem(tmp_path) -> None:
    ca = _ca_de_teste(tmp_path)
    with pytest.raises(ValueError):
        PortalHttps("http://127.0.0.1:8000", ca)
    portal = PortalHttps("https://127.0.0.1:8443", ca)
    try:
        assert portal.url_do_websocket == "wss://127.0.0.1:8443/api/v1/agent-gateway/connect"
        assert portal.url_do_portal("/api/v1/agent-gateway/uploads/x") == "https://127.0.0.1:8443/api/v1/agent-gateway/uploads/x"
        for fora in ("https://outro:8443/api/v1/agent-gateway/uploads/x", "http://127.0.0.1:8443/x", "//outro/x"):
            with pytest.raises(UrlDeOutraOrigem):
                portal.url_do_portal(fora)
    finally:
        portal.fechar()
    tls = contexto_tls(ca)
    assert tls.check_hostname is True and tls.get_ca_certs()[0]["subject"] == ((("commonName", "CA de teste do Portal"),),)
    assert len(tls.get_ca_certs()) == 1  # só a CA informada; o repositório do sistema não entra


def test_o_simulado_nao_manda_nada_fora_do_contrato(tmp_path) -> None:
    ca = _ca_de_teste(tmp_path)
    ag = AgentSimulado("https://127.0.0.1:8443", ca)
    ag.agent_id, ag.agent_instance_id = "agt_simulado", nova_instancia()
    try:
        with pytest.raises(ContractViolation):
            ag.enviar("agent.heartbeat", {"observed_at": ag.agora(), "resources": {"cpu_usage_percentage": 150}})
        with pytest.raises(ContractViolation):
            ag.enviar("execution.offer", {})  # tipo do outro sentido
        assert ag.agora().endswith("Z")
    finally:
        ag.fechar()
