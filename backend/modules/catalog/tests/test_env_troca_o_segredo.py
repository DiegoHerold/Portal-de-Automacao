"""ENV: trocar o segredo que a automação pede por um valor digitado ou outro segredo (22/12/2026, ADR-093).

Ex.: o GOB pede ``a.segredo("gob")`` e declara GOB_USUARIO/GOB_SENHA vindos de ``gob.usuario``/``gob.senha``. A pessoa
digita os valores no ENV: o plano manda as variáveis para o cofre da automação, o segredo ``gob`` deixa de ser cobrado,
e o pedido de ``gob`` na execução é respondido com os valores digitados.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from modules.catalog.application.requisitos import RequisitosRecusados
from modules.catalog.domain.requisitos import faltando, montar_plano
from modules.catalog.tests.test_requisitos import AGENT, PESSOA, RepoDeSegredos, _servico
from modules.governance.application.segredos import QuemPede, SegredoInvalido


def _gob() -> dict[str, Any]:
    return {
        "formato": "biason-requisitos/1",
        "variaveis": [
            {"nome": "GOB_USUARIO", "sensivel": True, "obrigatorio": False, "declarada": True,
             "fornecida_por": {"segredo": "gob", "campo": "usuario"}, "na_execucao": True, "origens": []},
            {"nome": "GOB_SENHA", "sensivel": True, "obrigatorio": False, "declarada": True,
             "fornecida_por": {"segredo": "gob", "campo": "senha"}, "na_execucao": True, "origens": []},
        ],
        "segredos": [{"chave": "gob", "campos": ["usuario", "senha"], "declarado": True, "obrigatorio": True}],
    }


DIGITADOS = {"variaveis": {"GOB_USUARIO": {"usar": True, "fonte": {"tipo": "valor"}},
                           "GOB_SENHA": {"usar": True, "fonte": {"tipo": "valor"}}}}


def test_sem_escolha_vem_do_segredo_que_a_automacao_pede() -> None:
    plano = montar_plano(_gob(), None, "gob-parcelamentos")
    assert [(v.segredo, v.campo, v.substitui) for v in plano.variaveis] == [("gob", "usuario", None), ("gob", "senha", None)]
    assert plano.substituicoes() == {}
    assert faltando(plano, {})[0]["segredo"] == "gob"


def test_valor_digitado_vale_no_lugar_do_segredo_e_ele_deixa_de_ser_cobrado() -> None:
    plano = montar_plano(_gob(), DIGITADOS, "gob-parcelamentos")
    usuario, senha = plano.variaveis
    assert (usuario.segredo, usuario.fonte, usuario.substitui) == ("ambiente.gob-parcelamentos", "valor", ("gob", "usuario"))
    assert senha.como_dict()["substitui"] == {"segredo": "gob", "campo": "senha"}
    assert plano.substituicoes() == {"gob": {"usuario": ("ambiente.gob-parcelamentos", "gob_usuario"),
                                             "senha": ("ambiente.gob-parcelamentos", "gob_senha")}}
    # O segredo gob continua declarado, mas os dois campos dele vêm de outro lugar: nada a cobrar dele.
    assert [f["segredo"] for f in faltando(plano, {})] == []


def test_outro_segredo_no_lugar_e_so_um_campo_trocado() -> None:
    decisoes = {"variaveis": {"GOB_SENHA": {"usar": True, "fonte": {"tipo": "segredo", "segredo": "gob2", "campo": "senha"}}}}
    plano = montar_plano(_gob(), decisoes, "gob-parcelamentos")
    assert plano.substituicoes() == {"gob": {"senha": ("gob2", "senha")}}
    # O usuário ainda vem do gob: ele continua cobrado, só pelo campo que ficou.
    assert [(f["segredo"], f["campos"]) for f in faltando(plano, {})] == [("gob", ["usuario"]), ("gob2", ["senha"])]
    # Voltar a escolher o próprio gob.senha não é troca.
    volta = {"variaveis": {"GOB_SENHA": {"usar": True, "fonte": {"tipo": "segredo", "segredo": "gob", "campo": "senha"}}}}
    assert montar_plano(_gob(), volta, "gob-parcelamentos").substituicoes() == {}


@dataclass
class RepoComExecucao(RepoDeSegredos):
    def contexto_do_job(self, task_execution_id: str, execution_attempt_id: str) -> Any:
        return (7, "exe_1", "running")


def _servico_do_gob() -> tuple[Any, Any, Any]:
    servico, _, auditoria, repo = _servico()
    segredos_repo = RepoComExecucao()
    servico.cofre.repo = segredos_repo
    repo.requisitos = _gob()
    return servico, segredos_repo, auditoria


EXECUCAO = QuemPede(task_execution_id="tx_1", execution_attempt_id="at_1", instancia_id="agt_1", tipo="agent")


def test_pedido_do_segredo_na_execucao_recebe_o_valor_digitado() -> None:
    servico, _, auditoria = _servico_do_gob()
    servico.gravar(7, {"decisoes": DIGITADOS}, PESSOA)
    servico.gravar(7, {"valores": {"ambiente.ic": {"gob_usuario": "joao", "gob_senha": "S3nh@"}}}, PESSOA)
    assert servico.ver(7)["pronto"]

    resposta = servico.cofre.entregar(EXECUCAO, ["gob"], substituicoes=servico.substituicoes)
    assert resposta == {"segredos": {"gob": {"campos": {"usuario": "joao", "senha": "S3nh@"}, "ocultos": ["senha", "usuario"]}},
                        "negados": {}}
    entregue = [e for e in auditoria if e.action == "segredo.entregue"][-1]
    assert entregue.metadata["trocados"] == {"usuario": "ambiente.ic", "senha": "ambiente.ic"}
    assert "S3nh@" not in str([e.metadata for e in auditoria])
    # Sem a troca (o caminho antigo), o gob não existe: negado.
    assert "gob" in servico.cofre.entregar(EXECUCAO, ["gob"])["negados"]
    # E o Agent põe as variáveis com os mesmos valores.
    assert servico.entregar(AGENT, 31, "maq-65", "execução")["variaveis"] == {"GOB_USUARIO": "joao", "GOB_SENHA": "S3nh@"}


def test_campo_trocado_nunca_leva_o_valor_antigo_do_segredo() -> None:
    servico, segredos_repo, _ = _servico_do_gob()
    gob = servico.cofre.criar(PESSOA, {"chave": "gob", "nome": "GOB", "campos": [
        {"nome": "usuario", "oculto": False, "valor": "velho"}, {"nome": "senha", "oculto": True, "valor": "antiga"}]})
    servico.cofre.ligar(PESSOA, gob["id"], 7)
    servico.gravar(7, {"decisoes": {"variaveis": {"GOB_SENHA": DIGITADOS["variaveis"]["GOB_SENHA"]}}}, PESSOA)
    campos = servico.cofre.entregar(EXECUCAO, ["gob"], substituicoes=servico.substituicoes)["segredos"]["gob"]["campos"]
    assert campos == {"usuario": "velho"}  # a senha digitada ainda está vazia: não vai a antiga
    servico.gravar(7, {"valores": {"ambiente.ic": {"gob_senha": "nova"}}}, PESSOA)
    campos = servico.cofre.entregar(EXECUCAO, ["gob"], substituicoes=servico.substituicoes)["segredos"]["gob"]["campos"]
    assert campos == {"usuario": "velho", "senha": "nova"}


def test_ver_o_valor_digitado_so_do_cofre_da_automacao() -> None:
    servico, _, auditoria = _servico_do_gob()
    servico.gravar(7, {"decisoes": DIGITADOS}, PESSOA)
    assert servico.revelar(7, "GOB_SENHA", PESSOA) == ""
    servico.gravar(7, {"valores": {"ambiente.ic": {"gob_senha": "S3nh@"}}}, PESSOA)
    assert servico.revelar(7, "GOB_SENHA", PESSOA) == "S3nh@"
    revelado = [e for e in auditoria if e.action == "segredo.revelado"][-1]
    assert revelado.metadata == {"campo": "gob_senha", "automacao": "7"}
    # Variável que vem de um segredo de reuso: o valor fica só na tela Segredos.
    servico.gravar(7, {"decisoes": {"variaveis": {}}}, PESSOA)
    with pytest.raises(RequisitosRecusados) as erro:
        servico.revelar(7, "GOB_SENHA", PESSOA)
    assert erro.value.status == 403
    with pytest.raises(RequisitosRecusados):
        servico.revelar(7, "NAO_EXISTE", PESSOA)
    with pytest.raises(SegredoInvalido):
        servico.cofre.revelar(PESSOA, 7, "gob", "senha")
