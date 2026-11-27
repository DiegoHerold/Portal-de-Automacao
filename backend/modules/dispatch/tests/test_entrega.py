"""Entrada do job nos dois modos (funções puras): a montagem é uma só; o Agent recebe o formato fechado."""

from __future__ import annotations

from modules.dispatch.domain.entrega import entrada_do_job, entrada_para_o_agent, quantos_itens
from modules.shared.infrastructure.contracts import validate_document

RETOMADA = {"execucao_anterior": "exe_1", "situacao_anterior": "erro", "etapas_concluidas": ["trocar_empresa"]}


def test_itens_gravados_levam_o_retrato_do_pedido_e_o_agent_recebe_o_formato_do_contrato() -> None:
    entrada = {"dados_dos_itens": [{"chave": "100", "grupo": "100", "configuracao": {"x": 1}, "atributos": None,
                                    "retomada": RETOMADA}]}
    montada = entrada_do_job({"competencia": "11/2026"}, entrada, [("100", "Empresa 100"), ("200", None)])
    assert montada == {"parametros": {"competencia": "11/2026"}, "itens": [
        {"chave": "100", "rotulo": "Empresa 100", "grupo": "100", "configuracao": {"x": 1}, "atributos": {},
         "retomada": RETOMADA},
        {"chave": "200", "rotulo": None, "grupo": None, "configuracao": {}, "atributos": {}},
    ]}
    assert entrada_para_o_agent(montada) == montada
    assert validate_document("enrollment/v1/attempt-input.schema.json", entrada_para_o_agent(montada)) is None


def test_retrato_sem_itens_gravados_vai_como_veio_no_direto_e_normalizado_para_o_agent() -> None:
    montada = entrada_do_job(None, {"itens": [{"chave": 7, "rotulo": 8, "configuracao": None, "extra": True}]})
    assert montada == {"parametros": {}, "itens": [{"chave": 7, "rotulo": 8, "configuracao": None, "extra": True}]}
    para_o_agent = entrada_para_o_agent(montada)
    assert para_o_agent == {"parametros": {}, "itens": [
        {"chave": "7", "rotulo": "8", "grupo": None, "configuracao": {}, "atributos": {}}]}
    assert validate_document("enrollment/v1/attempt-input.schema.json", para_o_agent) is None


def test_resumo_da_entrada_para_a_oferta() -> None:
    assert quantos_itens({"itens": ["a", "b"], "dados_dos_itens": [{"chave": "a"}, {"chave": "b"}]}) == 2
    assert quantos_itens({"itens": ["a", "b", "c"]}) == 3
    assert quantos_itens({"parameters": {"x": 1}}) == 0
    assert quantos_itens(None) == 0
