"""Requisitos da automação (Agent 0.5.0): o plano a partir da análise, os valores no cofre e a entrega ao Agent.

O cofre é o ``Segredos`` de verdade (Governança) sobre um repositório em memória e uma cifra de teste.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from modules.catalog.application.requisitos import RequisitosRecusados, ServicoDeRequisitos, juntar
from modules.catalog.domain.requisitos import (
    campo_da_variavel,
    descrever_faltando,
    faltando,
    montar_plano,
    segredo_da_maquina,
    segredo_proprio,
)
from modules.governance.application.segredos import QuemPede, Segredos

AGORA = datetime(2026, 12, 10, 12, tzinfo=UTC)


def _analise() -> dict[str, Any]:
    """O formato de ``portal_automacoes.requisitos`` (recorte da Integração Contábil)."""
    return {
        "formato": "biason-requisitos/1",
        "variaveis": [
            {"nome": "AMBIENTE", "sensivel": False, "obrigatorio": None, "descricao": "teste ou producao",
             "fornecida_por": None, "na_execucao": True, "origens": [{"arquivo": "a.py", "linha": 1, "tipo": "codigo"}]},
            {"nome": "EMAIL_COPIA", "sensivel": False, "obrigatorio": False, "descricao": "Só em produção",
             "fornecida_por": None, "na_execucao": True, "origens": []},
            {"nome": "OAFLOW_AGENT_TOKEN", "sensivel": True, "obrigatorio": False, "fornecida_por": None,
             "na_execucao": True, "origens": []},
            {"nome": "OPENADAPT_FLOW_SCRUB", "sensivel": False, "obrigatorio": False, "fornecida_por": None,
             "na_execucao": None, "origens": [{"arquivo": ".env.example", "linha": 9, "tipo": "exemplo"}]},
            {"nome": "DOMINIO_DB_USER", "sensivel": False, "obrigatorio": None,
             "fornecida_por": {"segredo": "dominio", "campo": "usuario"}, "na_execucao": None, "origens": []},
            {"nome": "DOMINIO_DB_PASSWORD", "sensivel": True, "obrigatorio": None,
             "fornecida_por": {"segredo": "dominio", "campo": "senha"}, "na_execucao": None, "origens": []},
        ],
        "segredos": [
            {"chave": "dominio", "campos": ["usuario", "senha", "banco"], "declarado": False, "obrigatorio": None},
            {"chave": "smtp", "campos": ["host", "senha"], "declarado": True, "obrigatorio": False},
        ],
        "divergencias": [{"codigo": "SEGREDO_NAO_DECLARADO", "gravidade": "aviso", "nome": "dominio", "mensagem": "x"}],
        "python": {"exata": "3.12.10"}, "execucao": {"modo": "tela"},
    }


# -- domínio ------------------------------------------------------------------------------------------------------
def test_plano_separa_o_que_vem_do_segredo_proprio_e_dos_segredos_da_automacao() -> None:
    plano = montar_plano(_analise(), None, "integracao-contabil")
    por_nome = {v.nome: v for v in plano.variaveis}
    proprio = segredo_proprio("integracao-contabil")

    assert por_nome["AMBIENTE"].segredo == proprio and por_nome["AMBIENTE"].campo == "ambiente"
    assert por_nome["AMBIENTE"].usar and por_nome["AMBIENTE"].obrigatorio
    assert por_nome["EMAIL_COPIA"].usar and not por_nome["EMAIL_COPIA"].obrigatorio  # "só em produção": opcional
    assert por_nome["OAFLOW_AGENT_TOKEN"].sensivel
    assert not por_nome["OPENADAPT_FLOW_SCRUB"].usar  # só no exemplo, fora da execução
    assert (por_nome["DOMINIO_DB_PASSWORD"].segredo, por_nome["DOMINIO_DB_PASSWORD"].campo) == ("dominio", "senha")

    segredos = {s.chave: s for s in plano.segredos}
    assert list(segredos) == [proprio, "dominio", "smtp"]
    assert dict(segredos[proprio].campos) == {"ambiente": False, "email_copia": False, "oaflow_agent_token": True}
    assert dict(segredos["dominio"].campos) == {"usuario": False, "senha": True, "banco": False}
    assert segredos["dominio"].obrigatorio and not segredos["smtp"].obrigatorio  # smtp declarado opcional


def test_decisoes_desligam_segredo_e_acrescentam_variavel() -> None:
    decisoes = {"segredos": {"smtp": {"usar": False}}, "variaveis": {"OPENADAPT_FLOW_SCRUB": {"usar": True}},
                "extras": [{"nome": "PASTA_DA_REDE", "descricao": "onde salvar"}]}
    plano = montar_plano(_analise(), decisoes, "integracao-contabil")
    nomes = {v.nome for v in plano.em_uso()}
    assert "OPENADAPT_FLOW_SCRUB" in nomes and "PASTA_DA_REDE" in nomes
    assert "smtp" not in plano.campos_por_segredo()
    extra = next(v for v in plano.variaveis if v.nome == "PASTA_DA_REDE")
    assert extra.origem == "pessoa" and extra.obrigatorio and extra.campo == "pasta_da_rede"


def test_faltando_aponta_o_que_preencher_sem_valores() -> None:
    plano = montar_plano(_analise(), None, "ic")
    itens = faltando(plano, {})
    assert [(i["segredo"], i["motivo"]) for i in itens] == [("ambiente.ic", "não existe"), ("dominio", "não existe")]
    assert itens[0]["variaveis"] == ["AMBIENTE"]  # opcional sem valor não segura a execução
    texto = descrever_faltando(itens)
    assert "AMBIENTE" in texto and "segredo dominio" in texto

    situacoes = {"ambiente.ic": {"existe": True, "ligado": True, "ativo": True, "com_valor": ["ambiente"]},
                 "dominio": {"existe": True, "ligado": True, "ativo": True, "com_valor": ["usuario", "senha"]}}
    assert [(i["segredo"], i["campos"]) for i in faltando(plano, situacoes)] == [("dominio", ["banco"])]
    situacoes["dominio"]["com_valor"].append("banco")
    situacoes["dominio"]["ligado"] = False
    assert faltando(plano, situacoes)[0]["motivo"] == "não está ligado à automação"


def test_campo_e_marca() -> None:
    assert campo_da_variavel("EMAIL_ADMIN") == "email_admin"
    assert campo_da_variavel("2FA-CODE") == "v_2fa_code"
    assert segredo_da_maquina("dominio", "MAQ_65") == "dominio.maquina.maq_65"
    plano = montar_plano(_analise(), None, "ic")
    a = plano.para_o_agent({"dominio": 1})
    assert a["marca"] == plano.para_o_agent({"dominio": 1})["marca"] != plano.para_o_agent({"dominio": 2})["marca"]
    assert all(set(v) == {"nome", "segredo", "campo", "obrigatorio"} for v in a["variaveis"])  # nunca valores


def test_juntar_usa_a_da_maquina_por_cima_e_ignora_fonte_que_nao_entrega() -> None:
    geral = {"existe": True, "ligado": True, "ativo": True, "vencido": False, "com_valor": ["usuario"]}
    maquina = {"existe": True, "ligado": True, "ativo": True, "vencido": False, "com_valor": ["senha"]}
    assert juntar(geral, maquina)["com_valor"] == ["senha", "usuario"]
    assert juntar(geral, {**maquina, "ativo": False})["com_valor"] == ["usuario"]
    assert juntar(None, None)["existe"] is False


# -- serviço com o cofre de verdade -------------------------------------------------------------------------------
class CifraDeTeste:
    key_id = "teste"

    def encrypt(self, value: str) -> str:
        return "c:" + value[::-1]

    def decrypt(self, value: str) -> str:
        return value[2:][::-1]


@dataclass
class _Segredo:
    id: str
    key: str
    name: str
    description: str | None
    campos: list[dict[str, Any]]
    status: str = "active"
    current_version_id: str | None = None
    created_at: datetime = AGORA
    updated_at: datetime = AGORA


@dataclass
class RepoDeSegredos:
    segredos: dict[str, _Segredo] = field(default_factory=dict)
    versoes: dict[str, Any] = field(default_factory=dict)
    ligacoes_: list[Any] = field(default_factory=list)

    def segredos_por_chave(self, chaves: list[str]) -> dict[str, _Segredo]:
        return {s.key: s for s in self.segredos.values() if s.key in chaves}

    def versao_atual(self, segredo: _Segredo) -> Any:
        return self.versoes.get(segredo.current_version_id)

    def ligacoes(self, *, segredo_id: str | None = None, automation_id: int | None = None, agora: Any = None) -> list[Any]:
        return [g for g in self.ligacoes_ if (segredo_id is None or g.secret_id == segredo_id)
                and (automation_id is None or g.grantee_id == str(automation_id))]

    def chave_existe(self, chave: str) -> bool:
        return any(s.key == chave for s in self.segredos.values())

    def automacao_existe(self, automation_id: int) -> bool:
        return automation_id == 7

    def segredo(self, segredo_id: str) -> _Segredo | None:
        return self.segredos.get(segredo_id)

    def criar(self, *, chave, nome, descricao, campos, cifrado, chave_da_cifra, expira_em, criado_por, agora) -> _Segredo:
        segredo = _Segredo(id=f"s{len(self.segredos) + 1}", key=chave, name=nome, description=descricao, campos=campos)
        self.segredos[segredo.id] = segredo
        self._versao(segredo, cifrado)
        return segredo

    def nova_versao(self, segredo, cifrado, chave_da_cifra, expira, criado_por, agora) -> None:
        self._versao(segredo, cifrado)

    def _versao(self, segredo: _Segredo, cifrado: str) -> None:
        numero = sum(1 for v in self.versoes.values() if v.secret_id == segredo.id) + 1
        versao = SimpleNamespace(id=f"{segredo.id}v{numero}", secret_id=segredo.id, version=numero, encrypted_value=cifrado,
                                 revoked_at=None, expires_at=None)
        self.versoes[versao.id] = versao
        segredo.current_version_id = versao.id

    def mudar(self, segredo: _Segredo, mudanca: dict[str, Any], agora: Any) -> None:
        for k, v in mudanca.items():
            setattr(segredo, k, v)

    def ligar(self, segredo_id: str, automation_id: int, agora: Any) -> None:
        self.ligacoes_.append(SimpleNamespace(secret_id=segredo_id, grantee_id=str(automation_id), created_at=agora))


class Auditoria(list):
    def append(self, event: Any) -> Any:  # noqa: D401 - a mesma assinatura do repositório
        super().append(event)


@dataclass
class RepoDeRequisitos:
    requisitos: dict[str, Any] | None
    decisoes_: dict[str, Any] = field(default_factory=dict)
    maquinas_: dict[str, str] = field(default_factory=lambda: {"maq-65": "MAQ65", "maq-70": "MAQ70"})

    def automacao(self, automation_id: int) -> tuple[str, str] | None:
        return ("ic", "Integração Contábil") if automation_id == 7 else None

    def versao_mais_nova(self, automation_id: int) -> Any:
        return (31, "0.4.0", self.requisitos)

    def versao(self, version_id: int) -> Any:
        return (7, "0.4.0", self.requisitos) if version_id == 31 else None

    def versao_anterior(self, automation_id: int) -> Any:
        return None  # uma versão só: nada a comparar

    def decisoes(self, automation_id: int) -> dict[str, Any]:
        return dict(self.decisoes_)

    def gravar_decisoes(self, automation_id, decisoes, user_id, agora) -> None:
        self.decisoes_ = decisoes

    def maquinas(self, automation_id: int) -> dict[str, str]:
        return dict(self.maquinas_)


def _servico() -> tuple[ServicoDeRequisitos, RepoDeSegredos, Auditoria, RepoDeRequisitos]:
    segredos_repo, auditoria = RepoDeSegredos(), Auditoria()
    cofre = Segredos(segredos_repo, CifraDeTeste(), auditoria, agora=lambda: AGORA)
    repo = RepoDeRequisitos(_analise())
    return ServicoDeRequisitos(repo, cofre, agora=lambda: AGORA), segredos_repo, auditoria, repo


PESSOA = SimpleNamespace(id=1, organization_id=None)
AGENT = QuemPede(task_execution_id="", execution_attempt_id="", instancia_id="agt_1", tipo="agent")


def test_preencher_so_os_valores_e_a_entrega_ao_agent() -> None:
    servico, segredos_repo, auditoria, _ = _servico()
    antes = servico.ver(7)
    assert not antes["pronto"] and antes["analisada"]
    assert {m["nome"] for m in antes["maquinas"]} == {"MAQ65", "MAQ70"}
    assert servico.faltando_para_executar(31, None)

    servico.gravar(7, {"valores": {"ambiente.ic": {"ambiente": "teste"},
                                   "dominio": {"usuario": "folha", "senha": "S3nh@", "banco": "Contabil"}}}, PESSOA)
    depois = servico.ver(7)
    assert depois["pronto"], depois["faltando"]
    assert depois["segredos"]["dominio"]["visiveis"] == {"usuario": "folha", "banco": "Contabil"}  # senha oculta
    assert "S3nh@" not in str(depois)
    assert servico.faltando_para_executar(31, "maq-65") == []

    entrega = servico.entregar(AGENT, 31, "maq-65", "testes de prontidão")
    assert entrega["variaveis"] == {"AMBIENTE": "teste", "DOMINIO_DB_USER": "folha", "DOMINIO_DB_PASSWORD": "S3nh@"}
    assert entrega["faltando"] == [] and "DOMINIO_DB_PASSWORD" in entrega["sensiveis"]
    ambiente = servico.para_o_estado_desejado(7, _analise(), "maq-65")
    assert ambiente["marca"] == entrega["marca"] and ambiente["faltando"] == []  # a mesma marca nos dois caminhos
    entregues = [e for e in auditoria if e.action == "segredo.entregue"]
    assert {e.metadata["chave"] for e in entregues} == {"ambiente.ic", "dominio"}
    assert "S3nh@" not in str([e.metadata for e in auditoria])

    # Valor vazio mantém o atual; o campo novo entra numa versão nova.
    servico.gravar(7, {"valores": {"ambiente.ic": {"ambiente": "", "email_copia": "x@y"}}}, PESSOA)
    assert servico.entregar(AGENT, 31, "maq-65", "execução")["variaveis"]["EMAIL_COPIA"] == "x@y"
    assert servico.entregar(AGENT, 31, "maq-65", "execução")["variaveis"]["AMBIENTE"] == "teste"
    assert servico.para_o_estado_desejado(7, _analise(), "maq-65")["marca"] != ambiente["marca"]  # o Agent retesta


def test_valor_da_maquina_vale_por_cima_do_geral() -> None:
    servico, segredos_repo, _, _ = _servico()
    servico.gravar(7, {"valores": {"ambiente.ic": {"ambiente": "teste"},
                                   "dominio": {"usuario": "folha", "senha": "geral", "banco": "Contabil"}}}, PESSOA)
    servico.gravar(7, {"maquina_id": "maq-70", "valores": {"dominio": {"senha": "da-70"}}}, PESSOA)
    assert servico.entregar(AGENT, 31, "maq-70", "execução")["variaveis"]["DOMINIO_DB_PASSWORD"] == "da-70"
    assert servico.entregar(AGENT, 31, "maq-65", "execução")["variaveis"]["DOMINIO_DB_PASSWORD"] == "geral"
    assert "dominio.maquina.maq-70" in {s.key for s in segredos_repo.segredos.values()}
    with pytest.raises(RequisitosRecusados):
        servico.gravar(7, {"maquina_id": "maq-99", "valores": {"dominio": {"senha": "x"}}}, PESSOA)


def test_recusa_segredo_ou_campo_fora_do_plano() -> None:
    servico, *_ = _servico()
    with pytest.raises(RequisitosRecusados, match="não faz parte"):
        servico.gravar(7, {"valores": {"outro": {"x": "1"}}}, PESSOA)
    with pytest.raises(RequisitosRecusados, match="campo porta"):
        servico.gravar(7, {"valores": {"dominio": {"porta": "1"}}}, PESSOA)
    with pytest.raises(RequisitosRecusados):
        servico.gravar(7, {"decisoes": {"variaveis": {"AMBIENTE": {"usar": "sim"}}}}, PESSOA)


def test_segredo_que_ja_existe_mantem_a_visibilidade_escolhida() -> None:
    servico, segredos_repo, _, _ = _servico()
    cofre = servico.cofre
    cofre.criar(PESSOA, {"chave": "dominio", "nome": "Domínio", "campos": [{"nome": "usuario", "oculto": True, "valor": "u"}]})
    servico.gravar(7, {"valores": {"dominio": {"senha": "s", "banco": "b"}}}, PESSOA)
    segredo = next(s for s in segredos_repo.segredos.values() if s.key == "dominio")
    assert {c["nome"]: c["oculto"] for c in segredo.campos} == {"usuario": True, "senha": True, "banco": False}
    assert len([s for s in segredos_repo.segredos.values() if s.key == "dominio"]) == 1  # reaproveitado, nunca duplicado


def test_entrega_sem_valor_obrigatorio_avisa_o_que_falta() -> None:
    servico, *_ = _servico()
    entrega = servico.entregar(AGENT, 31, "maq-65", "testes de prontidão")
    assert entrega["variaveis"] == {} and entrega["faltando"] == ["AMBIENTE", "DOMINIO_DB_PASSWORD", "DOMINIO_DB_USER"]


def test_versao_sem_analise_nao_pede_nada() -> None:
    servico, *_ = _servico()
    servico.repo.requisitos = None
    assert servico.faltando_para_executar(31, None) == []
    assert servico.para_o_estado_desejado(7, None, "maq-65") is None
    assert servico.ver(7)["analisada"] is False
