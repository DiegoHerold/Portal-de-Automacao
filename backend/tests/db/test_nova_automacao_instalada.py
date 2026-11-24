"""Nova automação instalada numa máquina, só pelo Portal (Fase 1 de "incluir automação", 18/11/2026).

Criar (sem manifesto) -> código já com a máquina -> inscrição entra aprovada -> a automação se
apresenta e a primeira tabela entra direto no cadastro.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from tests.db.semente import maquina
from tests.db.test_modo_direto_inscricao import Instancia


@pytest.fixture
def admin(cliente):
    from modules.access.api.dependencies import get_current_user

    cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, email="admin@teste.invalid", role=SimpleNamespace(slug="admin"), category_permissions=[], permissions=[])


def _auditoria(sessao, acao: str, recurso: str) -> list[tuple]:
    sessao.expire_all()
    return [tuple(r) for r in sessao.execute(text(
        "SELECT actor_type, actor_id, metadata FROM audit_events WHERE action = :a AND resource_id = :r ORDER BY occurred_at"),
        {"a": acao, "r": recurso})]


def test_criar_pelo_portal_ligar_com_codigo_da_maquina_e_primeiro_cadastro(cliente, sessao, admin) -> None:
    sufixo = uuid.uuid4().hex[:6]
    categoria = cliente.post("/api/v1/categories", json={"name": f"Fiscal {sufixo}", "slug": f"fiscal-{sufixo}"}).json()["id"]
    pedido = {"nome": f"Conferência Fiscal · {sufixo}", "categoria_id": categoria, "modo": "tela", "tempo_maximo_horas": 2}

    # Criar: automação e versão publicada, sem manifesto. A chave sai do nome, sem acento.
    criada = cliente.post("/api/v1/automations/instalada", json=pedido)
    assert criada.status_code == 201, criada.text
    nova = criada.json()
    assert nova["chave"] == f"conferencia-fiscal-{sufixo}" and nova["versao"] == "1.0.0"
    automacao = cliente.get(f"/api/v1/automations/{nova['id']}").json()
    assert automacao["executor_type"] == "direto" and automacao["timeout_seconds"] == 7200
    (versao,) = cliente.get(f"/api/v1/automations/{nova['id']}/versions").json()
    assert versao["status"] == "published"
    manifesto = sessao.execute(text("SELECT manifest FROM automation_versions WHERE id = :v"), {"v": versao["id"]}).scalar_one()
    assert manifesto["entrypoint"] == {"type": "externa"} and manifesto["execution"] == {"mode": "tela", "timeout_seconds": 7200}
    # Mesmo nome de novo: outra chave. Dados ruins: 422 com a mensagem para a pessoa.
    assert cliente.post("/api/v1/automations/instalada", json=pedido).json()["chave"] == f"conferencia-fiscal-{sufixo}-2"
    for ruim, trecho in (({**pedido, "nome": "x"}, "nome"), ({**pedido, "modo": "nuvem"}, "executa"),
                         ({**pedido, "tempo_maximo_horas": 0}, "Tempo máximo"), ({**pedido, "categoria_id": "1"}, "categoria")):
        r = cliente.post("/api/v1/automations/instalada", json=ruim)
        assert r.status_code == 422 and trecho in r.text, r.text

    # Código já com a máquina: a inscrição entra aprovada, por quem gerou o código.
    base = f"/api/v1/automations/{nova['id']}/instancias-diretas/codigos"
    assert cliente.post(base, json={"maquina_id": "mch_nao_existe"}).status_code == 422
    mch = maquina(sessao, f"MAQ-{sufixo}")
    gerado = cliente.post(base, json={"maquina_id": mch})
    assert gerado.status_code == 201 and gerado.json()["maquina_id"] == mch
    instancia = Instancia(cliente)
    inscricao = instancia.inscrever(gerado.json()["codigo"])
    assert inscricao.status_code == 201 and inscricao.json()["status"] == "aprovada"
    sessao_aberta = instancia.sessao().json()
    assert sessao_aberta["status"] == "aprovada"
    (ator_tipo, ator, metadados), = _auditoria(sessao, "direto.instancia.aprovar", instancia.id)
    assert (ator_tipo, ator) == ("user", "1") and metadados["via"].startswith("codigo:dec_")
    (lista,) = [i for i in cliente.get(f"/api/v1/automations/{nova['id']}/instancias-diretas").json()["instancias"]]
    assert (lista["status"], lista["maquina_id"], lista["aprovada_por"]) == ("aprovada", mch, "1")
    # Sem máquina continua como antes: pendente.
    sem_maquina = Instancia(cliente)
    assert sem_maquina.inscrever(cliente.post(base).json()["codigo"]).json()["status"] == "pendente"

    # A automação se apresenta: o Portal ainda não tem itens, a primeira tabela entra direto.
    cab = {"Authorization": f"Bearer {sessao_aberta['token']}"}
    tabela = [{"chave": "10", "rotulo": "Empresa 10"}, {"chave": "11", "rotulo": "Empresa 11", "grupo": "10"}]
    declarada = cliente.post("/api/v1/direto/declaracao", headers=cab, json={
        "versao": "0.3.0", "parametros": [{"chave": "competencia", "rotulo": "Competência", "tipo": "mes_ano", "obrigatorio": True}],
        "itens": {"nome": "Empresa", "chave": "codigo", "grupo": "matriz"}, "tabela": tabela})
    assert declarada.status_code == 200, declarada.text
    assert declarada.json()["tabela"] == {"novos": 2, "alterados": 0, "iguais": 0, "erros": 0, "gravada": True}
    itens = cliente.get(f"/api/v1/automations/{nova['id']}/itens").json()
    assert [(i["chave"], i["grupo"]) for i in itens["itens"]] == [("10", None), ("11", "10")]
    assert cliente.get(f"/api/v1/automations/{nova['id']}/itens/proposta").json() is None
    assert [a[:2] for a in _auditoria(sessao, "automacao.itens.primeiro_cadastro", str(nova["id"]))] == [
        ("direct_instance", instancia.id)]

    # Daí em diante, diferença vira prévia para alguém aprovar.
    mudou = cliente.post("/api/v1/direto/declaracao", headers=cab, json={
        "itens": {"nome": "Empresa", "chave": "codigo", "grupo": "matriz"}, "tabela": [{"chave": "12", "rotulo": "Empresa 12"}]})
    assert "gravada" not in mudou.json()["tabela"]
    assert [n["chave"] for n in cliente.get(f"/api/v1/automations/{nova['id']}/itens/proposta").json()["novos"]] == ["12"]
    print(f"\ninstalada: criada sem manifesto ({nova['chave']}, versão publicada); código com {mch} -> inscrição aprovada; "
          f"1ª tabela gravada direto (2 itens); a 2ª virou prévia")
