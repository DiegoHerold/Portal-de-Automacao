"""ADR-096 no PostgreSQL: o papel abre a aba Automações, mas não libera nenhuma automação. Quem vê e quem
executa vem só dos times (categoria) ou de um acesso na própria automação; sem nenhum dos dois, nada aparece."""

from __future__ import annotations

import contextlib
import uuid
from types import SimpleNamespace

from sqlalchemy import text

from modules.access.infrastructure.adapters import build_access_adapters
from tests.db.semente import automacao, publicar
from tests.db.test_visao_do_operator import TABELA_DO_OPERATOR, _conceder, _papel, _usuario


@contextlib.contextmanager
def como(cliente, sessao, user_id: int, role_id: int, slug: str):
    """A pessoa como o login monta: papel e as categorias que os times dela dão."""
    from modules.access.api.dependencies import get_current_user

    pelos_times = build_access_adapters(sessao).access.categorias_pelos_times(user_id)
    anterior = cliente.app.dependency_overrides[get_current_user]
    cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=user_id, role_id=role_id, role=SimpleNamespace(id=role_id, slug=slug), category_permissions=[],
        team_category_permissions=pelos_times, permissions=[])
    try:
        yield
    finally:
        cliente.app.dependency_overrides[get_current_user] = anterior


def _time_que_ve(sessao, user_id: int, automation_id: int, *, executar: bool = False) -> None:
    org = sessao.execute(text("INSERT INTO access_organizations (key, name) VALUES (:k, 'Org teste') RETURNING id"),
                         {"k": f"org-{uuid.uuid4().hex[:8]}"}).scalar_one()
    time_id = sessao.execute(text("INSERT INTO access_teams (organization_id, key, name) VALUES (:o, :k, 'TI') RETURNING id"),
                             {"o": org, "k": f"t-{uuid.uuid4().hex[:6]}"}).scalar_one()
    sessao.execute(text("INSERT INTO access_team_memberships (team_id, user_id) VALUES (:t, :u)"), {"t": time_id, "u": user_id})
    categoria = sessao.execute(text("SELECT category_id FROM automations WHERE id = :a"), {"a": automation_id}).scalar_one()
    sessao.execute(text("INSERT INTO access_team_category_permissions (team_id, category_id, can_view, can_execute,"
                        " can_create, can_edit, can_delete, can_approve) VALUES (:t, :c, true, :e, false, false, false, false)"),
                   {"t": time_id, "c": categoria, "e": executar})
    sessao.commit()


def _ids(resposta) -> set[int]:
    assert resposta.status_code == 200, resposta.text
    return {item["id"] for item in resposta.json()}


def test_papel_com_a_aba_automacoes_nao_libera_nenhuma_automacao(cliente, sessao) -> None:
    sem_nada, versao = automacao(sessao)
    publicar(sessao, versao)
    papel = _papel(sessao, f"operador-{uuid.uuid4().hex[:6]}", TABELA_DO_OPERATOR)
    slug = sessao.execute(text("SELECT slug FROM roles WHERE id = :r"), {"r": papel}).scalar_one()
    pessoa = _usuario(sessao, papel)

    with como(cliente, sessao, pessoa, papel, slug):
        assert sem_nada not in _ids(cliente.get("/api/v1/automations"))
        assert cliente.get(f"/api/v1/automations/{sem_nada}").status_code == 403
        assert cliente.get(f"/api/v1/automations/{sem_nada}/maquinas-do-despacho").status_code == 403
        pedido = cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": versao, "parametros": {}})
        assert pedido.status_code == 403, pedido.text


def test_acesso_na_automacao_libera_so_aquela(cliente, sessao) -> None:
    det, versao_det = automacao(sessao)
    outra, _ = automacao(sessao)
    publicar(sessao, versao_det)
    papel = _papel(sessao, f"operador-{uuid.uuid4().hex[:6]}", TABELA_DO_OPERATOR)
    slug = sessao.execute(text("SELECT slug FROM roles WHERE id = :r"), {"r": papel}).scalar_one()
    pessoa = _usuario(sessao, papel)
    _conceder(sessao, det, pessoa, ["ver_execucoes"])

    with como(cliente, sessao, pessoa, papel, slug):
        visiveis = _ids(cliente.get("/api/v1/automations"))
        assert det in visiveis and outra not in visiveis
        assert cliente.get(f"/api/v1/automations/{det}").status_code == 200
        assert cliente.get(f"/api/v1/automations/{det}/maquinas-do-despacho").status_code == 200  # ver pela concessão
        # Só "Ver execuções": executar continua pedindo a ação Executar.
        pedido = cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": versao_det, "parametros": {}})
        assert pedido.status_code == 403, pedido.text


def test_time_com_ver_na_categoria_libera_a_categoria(cliente, sessao) -> None:
    da_categoria, _ = automacao(sessao)
    fora, _ = automacao(sessao)
    papel = _papel(sessao, f"operador-{uuid.uuid4().hex[:6]}", TABELA_DO_OPERATOR)
    slug = sessao.execute(text("SELECT slug FROM roles WHERE id = :r"), {"r": papel}).scalar_one()
    pessoa = _usuario(sessao, papel)
    _time_que_ve(sessao, pessoa, da_categoria)

    with como(cliente, sessao, pessoa, papel, slug):
        visiveis = _ids(cliente.get("/api/v1/automations"))
        assert da_categoria in visiveis and fora not in visiveis
        assert cliente.get(f"/api/v1/automations/{da_categoria}").status_code == 200
        assert cliente.get(f"/api/v1/automations/{da_categoria}/maquinas-do-despacho").status_code == 200
