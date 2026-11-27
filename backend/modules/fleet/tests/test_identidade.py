"""Identidade do Agent e o que é comum com a instância direta (sem banco)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from modules.fleet.domain import identidade, instancia_direta
from modules.fleet.domain.identidade import (
    TransicaoInvalida,
    codigo_de_conferencia,
    codigos_iguais,
    instancia_voltou,
    mensagem_assinada_do_agent,
    normalizar_codigo_de_conferencia,
    transicao_do_agent,
)
from modules.fleet.domain.maquina import CampoDaMaquinaInvalido, campos_da_maquina
from modules.fleet.infrastructure.assinatura import assinatura_confere, chave_publica_der, validar_chave_publica

VETORES = Path(__file__).resolve().parents[4] / "contracts" / "enrollment" / "v1" / "test-vectors.json"


def _vetores() -> dict:
    return json.loads(VETORES.read_text(encoding="utf-8"))


def test_codigo_de_conferencia_confere_com_os_vetores_do_contrato() -> None:
    for vetor in _vetores()["codigo_de_conferencia"]["vetores"]:
        pem = validar_chave_publica(vetor["public_key_pem"])
        assert codigo_de_conferencia(chave_publica_der(pem)) == vetor["codigo"], vetor["descricao"]


def test_mensagem_assinada_e_assinaturas_conferem_com_os_vetores_do_contrato() -> None:
    vetores = _vetores()
    for vetor in vetores["mensagem_assinada"]["vetores"]:
        mensagem = mensagem_assinada_do_agent(vetor["agent_id"], vetor["agent_instance_id"], vetor["challenge_id"],
                                              vetor["nonce"])
        assert mensagem == vetor["mensagem"].encode("utf-8")
    for vetor in vetores["assinaturas"]["vetores"]:
        conferiu = assinatura_confere(vetor["public_key_pem"], vetor["mensagem"].encode("utf-8"), vetor["assinatura_base64"])
        assert conferiu is vetor["valida"], vetor["descricao"]


def test_codigo_digitado_aceita_minusculas_e_sem_hifen() -> None:
    assert normalizar_codigo_de_conferencia("c6grv254zx") == "C6GRV-254ZX"
    assert normalizar_codigo_de_conferencia(" c6grv-254zx ") == "C6GRV-254ZX"
    assert normalizar_codigo_de_conferencia("C6GRV-254Z") is None  # curto
    assert normalizar_codigo_de_conferencia("C6GRV-2540X") is None  # 0 não existe no base32
    assert normalizar_codigo_de_conferencia(None) is None
    assert codigos_iguais("c6grv254zx", "C6GRV-254ZX") and not codigos_iguais("C6GRV254ZY", "C6GRV-254ZX")


def test_assinatura_do_modo_direto_nao_vale_como_do_agent() -> None:
    agent = mensagem_assinada_do_agent("agt_x", "agi_y", "chl_z", "n")
    direto = instancia_direta.mensagem_assinada("agt_x", "chl_z", "n")
    assert agent.startswith(b"portal-automacoes/agent/1|") and direto.startswith(b"portal-automacoes/direto/1|")
    assert agent != direto


def test_instancia_direta_so_reexporta_o_comum() -> None:
    for nome in ("APROVADA", "PENDENTE", "QUARENTENA", "REVOGADA", "ESTADOS", "VALIDADE_DESAFIO", "DURACAO_SESSAO",
                 "TRANSICOES", "DESTINO", "TransicaoInvalida", "hash_de", "pode_abrir_sessao", "pode_receber_jobs",
                 "transicao"):
        assert getattr(instancia_direta, nome) is getattr(identidade, nome), nome
    # O comportamento do direto não mudou (mensagens e validades iguais às de antes).
    assert instancia_direta.VALIDADE_DESAFIO == timedelta(seconds=60)
    assert instancia_direta.DURACAO_SESSAO == timedelta(minutes=10)
    assert instancia_direta.VALIDADE_CODIGO == timedelta(minutes=30)
    assert instancia_direta.PROTOCOLO == "portal-automacoes/direto/1"
    assert instancia_direta.transicao("pendente", "aprovar", maquina="mch_1") == "aprovada"
    with pytest.raises(TransicaoInvalida, match="Instância revogada não pode receber 'aprovar'"):
        instancia_direta.transicao("revogada", "aprovar", maquina="mch_1")
    with pytest.raises(TransicaoInvalida, match="Para aprovar, escolha a máquina onde a instância roda"):
        instancia_direta.transicao("pendente", "aprovar")
    assert instancia_direta.pode_abrir_sessao("pendente") and not instancia_direta.pode_abrir_sessao("revogada")
    assert instancia_direta.normalizar_codigo("abcd1234efgh5678") == "ABCD-1234-EFGH-5678"


def test_transicoes_do_agent() -> None:
    assert transicao_do_agent("aprovada", "quarentena", maquina="mch_1") == "quarentena"
    assert transicao_do_agent("quarentena", "aprovar", maquina="mch_1") == "aprovada"
    assert transicao_do_agent("aprovada", "revogar", maquina=None) == "revogada"
    with pytest.raises(TransicaoInvalida, match="Agent com identidade revogada"):
        transicao_do_agent("revogada", "aprovar", maquina="mch_1")  # revogar é definitivo
    with pytest.raises(TransicaoInvalida, match="sem máquina"):
        transicao_do_agent("quarentena", "aprovar", maquina=None)
    with pytest.raises(TransicaoInvalida):
        transicao_do_agent("quarentena", "quarentena", maquina="mch_1")


def test_instancia_que_volta_depois_de_outra_e_identidade_duplicada() -> None:
    t = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)
    def em(minutos: int) -> datetime:
        return t + timedelta(minutes=minutos)

    assert not instancia_voltou([], "agi_a")
    assert not instancia_voltou([(em(0), "agi_a"), (em(9), "agi_a")], "agi_a")  # renovação
    assert not instancia_voltou([(em(0), "agi_a"), (em(5), "agi_b")], "agi_b")  # o Agent reiniciou
    assert not instancia_voltou([(em(0), "agi_a"), (em(5), "agi_b")], "agi_c")
    assert instancia_voltou([(em(5), "agi_b"), (em(0), "agi_a")], "agi_a")  # A, B e A de novo (fora de ordem)


def test_campos_da_maquina() -> None:
    assert campos_da_maquina({}) == {}
    assert campos_da_maquina({"tipo": "dedicada"}) == {"tipo": "dedicada", "horario_da_pessoa": None}
    pc = campos_da_maquina({"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [3, 1], "inicio": "07:00", "fim": "19:00"},
                            "simultaneas_segundo_plano": 2})
    assert pc["horario_da_pessoa"]["dias"] == [1, 3]
    for ruim in ({"tipo": "servidor"}, {"simultaneas_segundo_plano": 21}, {"simultaneas_segundo_plano": "2"},
                 {"tipo": "dedicada", "horario_da_pessoa": {"dias": [1], "inicio": "07:00", "fim": "19:00"}},
                 {"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [], "inicio": "07:00", "fim": "19:00"}},
                 {"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [1, 1], "inicio": "07:00", "fim": "19:00"}},
                 {"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [1], "inicio": "24:00", "fim": "19:00"}},
                 {"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [1], "inicio": "07:00", "fim": "07:00"}},
                 {"tipo": "pc_funcionario", "horario_da_pessoa": {"dias": [1], "inicio": "07:00"}}):
        with pytest.raises(CampoDaMaquinaInvalido):
            campos_da_maquina(ruim)
    with pytest.raises(CampoDaMaquinaInvalido):  # a máquina já é dedicada: horário não cabe
        campos_da_maquina({"horario_da_pessoa": {"dias": [1], "inicio": "07:00", "fim": "19:00"}}, tipo_atual="dedicada")
