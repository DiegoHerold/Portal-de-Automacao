"""Fase 3 (09/12/2026): inventário, grupo e ambiente da máquina, catálogo de componentes e distribuição de uma versão
assinada para várias máquinas, no PostgreSQL de teste e pela API real.

As máquinas são de verdade (cadastro, aprovação e sessão do Agent); o inventário e o andamento chegam pelo roteador do
gateway, conferidos pelo contrato (``_envelope``). O pacote é um ZIP de verdade no armazenamento local, assinado pela
cadeia de teste.
"""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import text

from modules.shared.infrastructure.contracts import catalog, validate_document
from tests.db.confianca_de_teste import assinar_versao
from tests.db.semente import Agente, novo
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_execucao import _agent_com_sessao, _rotear
from tests.db.test_limites_e_limpeza import _definir_limite
from tests.db.test_times_e_maquinas import _pessoa, com_login

API = "/api/v1"
PYTHON = "3.12.10"
ESTADO_DESEJADO = "desired-state/v1/desired-state.schema.json"


def _agora(delta: timedelta = timedelta()) -> str:
    return (datetime.now(UTC) + delta).isoformat().replace("+00:00", "Z")


@pytest.fixture(autouse=True)
def _cenario_limpo(sessao, cliente):
    """Cada cenário só com as próprias máquinas e distribuições (o banco é da sessão) e o limite padrão. ``cliente``
    antes: a aplicação carrega todos os modelos (o limite grava pelo ORM)."""
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa'"))
    sessao.execute(text("DELETE FROM distribuicao_maquinas"))
    sessao.execute(text("DELETE FROM distribuicoes"))
    sessao.commit()
    _definir_limite(sessao, "distribuicao.simultaneas", 10)
    yield
    _definir_limite(sessao, "distribuicao.simultaneas", 10)
    # As máquinas deste cenário saem do limite de Agents cadastrados (o banco é um só para a suíte).
    sessao.rollback()
    sessao.execute(text("UPDATE agents SET identity_status = 'revogada', revoked_at = now() WHERE revoked_at IS NULL"
                        " AND machine_id IN (SELECT id FROM machines WHERE status = 'ativa')"))
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa'"))
    sessao.commit()


# --------------------------------------------------------------------------- apoio


def _versao(sessao, *, programas: list | None = None, acessos: list | None = None, modo: str = "segundo_plano",
            compatibilidade: dict | None = None, assinar: bool = True) -> SimpleNamespace:
    """Versão publicada de uma automação Python com pacote de verdade (automation.yaml, módulo e .python-version) e
    runtime publicado; ``assinar``: envelope assinado pela cadeia de teste."""
    from infrastructure.storage import get_package_storage

    sufixo = uuid.uuid4().hex[:8]
    chave = f"dist-{sufixo}"
    manifesto: dict[str, Any] = {
        "schema_version": "1.2", "automation": {"id": chave, "name": f"Distribuição {sufixo}", "version": "1.0.0"},
        "runtime": {"id": "python-desktop", "version": "3.12"},
        "entrypoint": {"type": "python-module", "module": "robo.cli"}, "execution": {"mode": modo}}
    requisitos = {**({"programas": programas} if programas else {}), **({"acessos": acessos} if acessos else {})}
    if requisitos:
        manifesto["requisitos"] = requisitos
    if compatibilidade:
        manifesto["compatibility"] = compatibilidade
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as pacote:
        pacote.writestr("automation.yaml", json.dumps(manifesto))
        pacote.writestr("robo/__init__.py", "")
        pacote.writestr("robo/cli.py", f"print('{chave}')\n")
        pacote.writestr(".python-version", f"{PYTHON}\n")
    conteudo = memoria.getvalue()
    sha256 = hashlib.sha256(conteudo).hexdigest()
    categoria = sessao.execute(text("INSERT INTO categories (name, slug, is_active) VALUES (:n, :s, true) RETURNING id"),
                               {"n": f"Distribuição {sufixo}", "s": f"dist-{sufixo}"}).scalar_one()
    automation_id = sessao.execute(text(
        "INSERT INTO automations (name, slug, key, category_id, executor_type, default_priority, timeout_seconds,"
        " max_retries, is_active, status) VALUES (:n, :s, :k, :c, 'agent', 'normal', 3600, 0, true, 'active') RETURNING id"),
        {"n": f"Distribuição {sufixo}", "s": chave, "k": chave, "c": categoria}).scalar_one()
    version_id = sessao.execute(text(
        "INSERT INTO automation_versions (automation_id, version, manifest, runtime_id, entrypoint_type, entrypoint,"
        " artifact_bucket, artifact_object_key, artifact_size, artifact_sha256, status, published_at)"
        " VALUES (:a, '1.0.0', CAST(:m AS jsonb), 'python-desktop', 'python-module', CAST(:e AS jsonb), 'local', 'x', 1, :h,"
        " 'published', now()) RETURNING id"),
        {"a": automation_id, "m": json.dumps(manifesto), "e": json.dumps(manifesto["entrypoint"]), "h": sha256}).scalar_one()
    runtime_id, versao_runtime, objeto, pacote_id = novo("rtm"), novo("rtv"), novo("obj"), novo("pkg")
    sessao.execute(text("INSERT INTO runtimes (id, key, name, status) VALUES (:i, :k, 'Python desktop', 'published')"),
                   {"i": runtime_id, "k": f"python-desktop-{runtime_id}"})
    sessao.execute(text("INSERT INTO runtime_versions (id, runtime_id, version, operating_system, architecture, status)"
                        " VALUES (:i, :r, '3.12', 'windows', 'x64', 'published')"), {"i": versao_runtime, "r": runtime_id})
    sessao.execute(text("INSERT INTO stored_objects (id, bucket, object_key, content_type, provider, status)"
                        " VALUES (:i, 'local', :k, 'application/zip', 'local', 'available')"), {"i": objeto, "k": f"{objeto}.zip"})
    sessao.execute(text("INSERT INTO automation_packages (id, automation_version_id, stored_object_id, package_format, file_name,"
                        " size_bytes, sha256, status) VALUES (:i, :v, :o, 'zip', 'pacote.zip', :n, :h, 'published')"),
                   {"i": pacote_id, "v": version_id, "o": objeto, "n": len(conteudo), "h": sha256})
    sessao.execute(text("UPDATE automation_versions SET package_id = :p, runtime_version_id = :r WHERE id = :v"),
                   {"p": pacote_id, "r": versao_runtime, "v": version_id})
    sessao.commit()
    caminho = get_package_storage().open_local_path("local", f"{objeto}.zip")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    if assinar:
        assinar_versao(sessao, version_id, conteudo)
    return SimpleNamespace(automation_id=automation_id, version_id=version_id, chave=chave, conteudo=conteudo,
                           sha256=sha256)


def _maquina(cliente, sessao) -> tuple[Agente, str]:
    """Máquina dedicada com Agent aprovado, conectado e na versão 0.1.0 (o estado desejado sai com ela)."""
    ag, token = _agent_com_sessao(cliente, sessao)
    sessao.execute(text("UPDATE agents SET current_version = '0.1.0' WHERE id = :a"), {"a": ag.agent_id})
    sessao.commit()
    return ag, token


def _inventario(sessao, ag: Agente, *, executaveis: list[str] = ("EXCEL.EXE",), arquitetura: str = "x64",
                python: bool = True, automacoes: list[dict] | None = None, observado: str | None = None,
                sessao_interativa: bool = True) -> None:
    payload = {
        "observed_at": observado or _agora(), "revision": 1, "hostname": f"pc-{ag.machine_id[-6:]}",
        "operating_system": "Windows 11 Pro", "operating_system_version": "10.0.26100", "architecture": arquitetura,
        "cpu_model": "Intel(R) Core(TM) i5-12400", "logical_processors": 12, "total_memory_mb": 16384,
        "disk_volumes": [{"name": "C:", "file_system": "NTFS", "total_mb": 488000, "free_mb": 120000}],
        "interactive_session_supported": sessao_interativa,
        "inventario": {
            "programas": [{"nome": "Microsoft 365 Apps for business - pt-br", "versao": "16.0.18129.20158"}],
            "executaveis": [{"nome": nome, "versao": "16.0.18129.20158"} for nome in executaveis],
            "runtimes": [{"chave": "python", "versao": PYTHON, "origem": "portal"}] if python else [],
            "drivers_odbc": [], "servicos": [{"nome": "Spooler", "estado": "executando", "inicio": "automatico"}],
            "automacoes": automacoes or [],
        },
    }
    _rotear(sessao, ag, "agent.profile.updated", payload)


def _andamento(sessao, ag: Agente, revisao: int, itens: list[dict[str, Any]]) -> None:
    payload = {"revision_applied": max(revisao - 1, 0), "revision_target": revisao, "observed_at": _agora(),
               "items": [{"kind": "automation", "since": _agora(), **item} for item in itens]}
    _rotear(sessao, ag, "agent.desired_state.status", payload)


def _revisao(sessao, machine_id: str) -> int:
    sessao.expire_all()
    return sessao.execute(text("SELECT revisao FROM estados_desejados WHERE machine_id = :m"), {"m": machine_id}).scalar_one()


def _ultimo_estado_desejado(sessao, agent_id: str) -> dict[str, Any]:
    sessao.expire_all()
    return sessao.execute(text("SELECT payload FROM agent_commands WHERE agent_id = :a AND message_type = 'agent.desired_state'"
                               " ORDER BY command_sequence DESC LIMIT 1"), {"a": agent_id}).scalar_one()


def _por_maquina(detalhe: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m["maquina_id"]: m for m in detalhe["maquinas"]}


def _detalhe(cliente, dist_id: str) -> dict[str, Any]:
    resposta = cliente.get(f"{API}/distribuicoes/{dist_id}")
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _criar(cliente, versao: SimpleNamespace, maquinas: list[str]) -> dict[str, Any]:
    resposta = cliente.post(f"{API}/distribuicoes", json={"versao_id": versao.version_id, "maquinas": maquinas,
                                                         "confirmado": True})
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def _auditoria(sessao, acao: str, recurso: str) -> list[dict[str, Any]]:
    sessao.expire_all()
    return [dict(a or {}) for (a,) in sessao.execute(text(
        "SELECT after FROM audit_events WHERE action = :a AND resource_id = :r"), {"a": acao, "r": recurso})]


# --------------------------------------------------------------------------- inventário, grupo e ambiente


def test_inventario_fica_o_mais_novo_e_aparece_na_maquina(cliente, sessao) -> None:
    ag, _ = _maquina(cliente, sessao)
    sem = cliente.get(f"{API}/maquinas/{ag.machine_id}/inventario")
    assert sem.status_code == 404 and "ainda não mandou" in sem.text
    assert cliente.get(f"{API}/maquinas/mch_nao_existe/inventario").status_code == 404

    _inventario(sessao, ag, executaveis=["EXCEL.EXE", "chrome.exe"])
    _inventario(sessao, ag, executaveis=["velho.exe"], observado=_agora(timedelta(hours=-2)))  # atrasado: não apaga
    resposta = cliente.get(f"{API}/maquinas/{ag.machine_id}/inventario")
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["maquina_id"] == ag.machine_id and corpo["desatualizado"] is False
    assert corpo["agent_versao"] == "0.1.0"
    assert corpo["sistema"]["nome"] == "Windows 11 Pro" and corpo["sistema"]["memoria_mb"] == 16384
    assert corpo["sistema"]["discos"] == [{"nome": "C:", "sistema_de_arquivos": "NTFS", "total_mb": 488000, "livre_mb": 120000}]
    assert corpo["sistema"]["sessao_interativa"] is True
    assert [e["nome"] for e in corpo["inventario"]["executaveis"]] == ["EXCEL.EXE", "chrome.exe"]
    # O perfil de antes (agent_machine_profiles) continua sendo gravado.
    assert sessao.execute(text("SELECT count(*) FROM agent_machine_profiles WHERE agent_id = :a"),
                          {"a": ag.agent_id}).scalar_one() == 2


def test_grupo_e_ambiente_da_maquina(cliente, sessao) -> None:
    ag, _ = _maquina(cliente, sessao)
    rota = f"{API}/maquinas/{ag.machine_id}"
    inicial = next(m for m in cliente.get(f"{API}/maquinas").json()["maquinas"] if m["id"] == ag.machine_id)
    assert inicial["grupo"] is None and inicial["ambiente"] == "producao"
    alterada = cliente.patch(rota, json={"grupo": "  Fiscal  ", "ambiente": "homologacao"})
    assert alterada.status_code == 200, alterada.text
    assert alterada.json()["grupo"] == "Fiscal" and alterada.json()["ambiente"] == "homologacao"
    lista = next(m for m in cliente.get(f"{API}/maquinas").json()["maquinas"] if m["id"] == ag.machine_id)
    assert (lista["grupo"], lista["ambiente"]) == ("Fiscal", "homologacao")
    assert cliente.patch(rota, json={"ambiente": "teste"}).status_code == 422
    assert cliente.patch(rota, json={"grupo": "x" * 81}).status_code == 422
    assert cliente.patch(rota, json={"grupo": ""}).json()["grupo"] is None


# --------------------------------------------------------------------------- componentes


def test_catalogo_de_componentes(cliente, sessao) -> None:
    lista = cliente.get(f"{API}/componentes")
    assert lista.status_code == 200, lista.text
    chaves = {c["chave"] for c in lista.json()}
    assert {"python", "excel", "word", "chrome", "edge", "firefox"} <= chaves
    python = next(c for c in lista.json() if c["chave"] == "python")
    assert python["instalacao"] == "portal" and python["runtime_chave"] == "python"

    chave = f"leitor-{uuid.uuid4().hex[:6]}"
    corpo = {"chave": chave, "nome": "Leitor de PDF", "tipo": "programa", "instalacao": "manual",
             "regras": [{"tipo": "programa", "padrao": "^Leitor (Antigo|Novo)"}], "instrucoes": "Instale pelo TI."}
    criado = cliente.post(f"{API}/componentes", json=corpo)
    assert criado.status_code == 201, criado.text
    assert criado.json()["usado_por"] == 0 and criado.json()["ativo"] is True
    assert cliente.post(f"{API}/componentes", json=corpo).status_code == 409
    recusa = cliente.post(f"{API}/componentes", json={**corpo, "chave": f"{chave}-2",
                                                      "regras": [{"tipo": "programa", "padrao": "(?=x)y"}]})
    assert recusa.status_code == 422 and "(?" in recusa.json()["error"]["message"]
    assert cliente.post(f"{API}/componentes", json={**corpo, "chave": f"{chave}-3", "instalacao": "portal"}).status_code == 422

    alterado = cliente.put(f"{API}/componentes/{chave}", json={"nome": "Leitor", "precisa_admin": True})
    assert alterado.status_code == 200, alterado.text
    assert alterado.json()["nome"] == "Leitor" and alterado.json()["regras"] == corpo["regras"]
    assert cliente.put(f"{API}/componentes/{chave}", json={"chave": "outra"}).status_code == 422
    assert cliente.put(f"{API}/componentes/nao-existe", json={"nome": "x"}).status_code == 404

    # Pedido por uma versão publicada: não apaga (desative).
    _versao(sessao, programas=[chave])
    usado = next(c for c in cliente.get(f"{API}/componentes").json() if c["chave"] == chave)
    assert usado["usado_por"] == 1
    em_uso = cliente.delete(f"{API}/componentes/{chave}")
    assert em_uso.status_code == 409 and "Desative" in em_uso.json()["error"]["message"]
    assert cliente.put(f"{API}/componentes/{chave}", json={"ativo": False}).json()["ativo"] is False

    livre = cliente.post(f"{API}/componentes", json={**corpo, "chave": f"{chave}-livre"})
    assert livre.status_code == 201
    assert cliente.delete(f"{API}/componentes/{chave}-livre").status_code == 204
    assert cliente.delete(f"{API}/componentes/{chave}-livre").status_code == 404

    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cab:
        assert cliente.get(f"{API}/componentes", headers=cab).status_code == 403
        assert cliente.post(f"{API}/componentes", json={**corpo, "chave": "x-y"}, headers=cab).status_code == 403


# --------------------------------------------------------------------------- prévia


def _componente_do_portal(cliente) -> str:
    chave = f"motor-{uuid.uuid4().hex[:6]}"
    resposta = cliente.post(f"{API}/componentes", json={
        "chave": chave, "nome": "Motor de relatórios", "tipo": "runtime", "instalacao": "portal", "runtime_chave": "motor",
        "regras": [{"tipo": "executavel", "padrao": "motor.exe"}]})
    assert resposta.status_code == 201, resposta.text
    return chave


def test_previa_classifica_cada_maquina(cliente, sessao) -> None:
    motor = _componente_do_portal(cliente)
    versao = _versao(sessao, programas=[{"id": "excel", "versao": ">=16"}, motor], acessos=["https://sefaz.rs.gov.br"],
                     compatibilidade={"arquiteturas": ["x64"]})
    compativel, _ = _maquina(cliente, sessao)
    _inventario(sessao, compativel, executaveis=["EXCEL.EXE", "motor.exe"])
    instalar, _ = _maquina(cliente, sessao)
    _inventario(sessao, instalar, executaveis=["EXCEL.EXE"])
    intervencao, _ = _maquina(cliente, sessao)
    _inventario(sessao, intervencao, executaveis=["motor.exe"])
    incompativel, _ = _maquina(cliente, sessao)
    _inventario(sessao, incompativel, executaveis=["EXCEL.EXE", "motor.exe"], arquitetura="arm64")
    offline, _ = _maquina(cliente, sessao)
    _inventario(sessao, offline, executaveis=["EXCEL.EXE", "motor.exe"])
    sessao.execute(text("UPDATE agents SET connectivity_status = 'disconnected' WHERE id = :a"), {"a": offline.agent_id})
    sessao.commit()
    sem_inventario, _ = _maquina(cliente, sessao)
    velho, _ = _maquina(cliente, sessao)
    _inventario(sessao, velho, executaveis=["EXCEL.EXE", "motor.exe"], observado=_agora(timedelta(hours=-30)))

    resposta = cliente.get(f"{API}/distribuicoes/previa", params={"versao_id": versao.version_id})
    assert resposta.status_code == 200, resposta.text
    previa = resposta.json()
    assert previa["versao"] == {"id": versao.version_id, "automation_id": versao.automation_id,
                                "automacao": previa["versao"]["automacao"], "chave": versao.chave, "versao": "1.0.0",
                                "assinada": True, "modo": "segundo_plano", "python": PYTHON}
    assert previa["limite_simultaneas"] == 10
    maquinas = {m["id"]: m for m in previa["maquinas"]}
    classes = {ag.machine_id: maquinas[ag.machine_id]["classe"] for ag in
               (compativel, instalar, intervencao, incompativel, offline, sem_inventario, velho)}
    assert classes == {compativel.machine_id: "compativel", instalar.machine_id: "compativel_com_instalacao",
                       intervencao.machine_id: "requer_intervencao", incompativel.machine_id: "incompativel",
                       offline.machine_id: "offline", sem_inventario.machine_id: "nao_verificada",
                       velho.machine_id: "nao_verificada"}
    assert previa["resumo"]["total"] == len(previa["maquinas"]) == 7
    assert previa["resumo"]["por_classe"]["nao_verificada"] == 2

    motivos = {m["requisito"]: m for m in maquinas[compativel.machine_id]["motivos"]}
    assert motivos["Microsoft Excel"]["situacao"] == "ok" and motivos[f"Python {PYTHON}"]["situacao"] == "ok"
    assert motivos["https://sefaz.rs.gov.br"]["situacao"] == "a_conferir"
    assert {m["requisito"]: m["situacao"] for m in maquinas[instalar.machine_id]["motivos"]}["Motor de relatórios"] == "instalar"
    assert {m["requisito"]: m["situacao"] for m in maquinas[intervencao.machine_id]["motivos"]}["Microsoft Excel"] == "intervencao"
    assert {m["requisito"]: m["situacao"] for m in maquinas[incompativel.machine_id]["motivos"]}["arquitetura"] == "impeditivo"
    assert maquinas[offline.machine_id]["online"] is False and maquinas[compativel.machine_id]["online"] is True
    assert maquinas[sem_inventario.machine_id]["inventario_em"] is None
    assert maquinas[velho.machine_id]["inventario_desatualizado"] is True
    assert {"excel", motor} <= set(maquinas[compativel.machine_id]["componentes_achados"])
    assert maquinas[compativel.machine_id]["em_distribuicao"] is None
    assert maquinas[compativel.machine_id]["pronta_nesta_versao"] is False


def test_versao_sem_assinatura_e_pessoa_sem_permissao(cliente, sessao) -> None:
    versao = _versao(sessao, assinar=False)
    ag, _ = _maquina(cliente, sessao)
    previa = cliente.get(f"{API}/distribuicoes/previa", params={"versao_id": versao.version_id})
    assert previa.status_code == 409, previa.text
    assert previa.json()["error"]["message"] == "Assine a versão na janela do Portal Biason antes de distribuir."
    criar = cliente.post(f"{API}/distribuicoes", json={"versao_id": versao.version_id, "maquinas": [ag.machine_id],
                                                      "confirmado": True})
    assert criar.status_code == 409 and criar.json()["error"]["code"] == "VERSAO_NAO_ASSINADA"
    assert cliente.get(f"{API}/distribuicoes/previa", params={"versao_id": 999999999}).status_code == 404

    assinada = _versao(sessao)
    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cab:
        assert cliente.get(f"{API}/distribuicoes/previa", params={"versao_id": assinada.version_id},
                           headers=cab).status_code == 403
        assert cliente.post(f"{API}/distribuicoes", json={"versao_id": assinada.version_id, "maquinas": [ag.machine_id],
                                                          "confirmado": True}, headers=cab).status_code == 403
        assert cliente.get(f"{API}/distribuicoes", headers=cab).status_code == 403
    sessao.expire_all()
    assert sessao.execute(text("SELECT count(*) FROM distribuicoes")).scalar_one() == 0


# --------------------------------------------------------------------------- criar, andamento, tentar de novo, cancelar


def test_criar_bloqueia_enfileira_e_admite_no_limite(cliente, sessao) -> None:
    _definir_limite(sessao, "distribuicao.simultaneas", 2)
    versao = _versao(sessao, programas=["excel"], compatibilidade={"arquiteturas": ["x64"]})
    a, _ = _maquina(cliente, sessao)
    b, _ = _maquina(cliente, sessao)
    c, _ = _maquina(cliente, sessao)
    bloqueada, _ = _maquina(cliente, sessao)
    pronta, _ = _maquina(cliente, sessao)
    for ag in (a, b, c):
        _inventario(sessao, ag)
    _inventario(sessao, bloqueada, arquitetura="arm64")
    _inventario(sessao, pronta, automacoes=[{"chave": versao.chave, "versao": "1.0.0", "pronta": True}])

    corpo = {"versao_id": versao.version_id, "maquinas": [a.machine_id, b.machine_id]}
    assert cliente.post(f"{API}/distribuicoes", json=corpo).status_code == 422  # sem confirmar
    repetidas = cliente.post(f"{API}/distribuicoes", json={**corpo, "maquinas": [a.machine_id, a.machine_id],
                                                           "confirmado": True})
    assert repetidas.status_code == 422 and "mais de uma vez" in repetidas.text

    escolhidas = [a.machine_id, b.machine_id, c.machine_id, bloqueada.machine_id, pronta.machine_id]
    detalhe = _criar(cliente, versao, escolhidas)
    linhas = _por_maquina(detalhe)
    assert {m: linhas[m]["estado"] for m in escolhidas} == {
        a.machine_id: "enviada", b.machine_id: "enviada", c.machine_id: "na_fila",
        bloqueada.machine_id: "bloqueada", pronta.machine_id: "pronta"}
    assert linhas[bloqueada.machine_id]["motivos"][0]["requisito"] == "arquitetura"
    assert linhas[bloqueada.machine_id]["classe_na_previa"] == "incompativel"
    assert [h["estado"] for h in linhas[a.machine_id]["historico"]] == ["na_fila", "enviada"]
    assert linhas[pronta.machine_id]["historico"][0]["detalhe"] == "Já estava pronta na máquina."
    assert detalhe["situacao"] == "em_andamento" and detalhe["limite_simultaneas"] == 2
    assert detalhe["contagem"] == {"enviada": 2, "na_fila": 1, "bloqueada": 1, "pronta": 1}
    assert detalhe["criada_por"]

    sessao.expire_all()
    preparos = {m for (m,) in sessao.execute(text("SELECT machine_id FROM preparos_de_automacao WHERE automation_version_id = :v"),
                                             {"v": versao.version_id})}
    assert preparos == {a.machine_id, b.machine_id, pronta.machine_id}
    for ag in (a, b):
        payload = _ultimo_estado_desejado(sessao, ag.agent_id)
        item = next(i for i in payload["automations"] if i["key"] == versao.chave)
        assert item["requisitos"]["programas"][0]["chave"] == "excel"
        assert item["requisitos"]["programas"][0]["regras"] == [{"tipo": "executavel", "padrao": "excel.exe"}]
        assert {"key": "python", "version": PYTHON} in payload["runtimes"]
        assert validate_document(ESTADO_DESEJADO, payload) is None

    criada = _auditoria(sessao, "distribuicao.criada", detalhe["id"])
    assert criada and criada[0]["maquinas"] == escolhidas and criada[0]["contagem"]["bloqueada"] == 1
    lista = cliente.get(f"{API}/distribuicoes", params={"versao_id": versao.version_id}).json()
    assert [d["id"] for d in lista] == [detalhe["id"]] and lista[0]["situacao"] == "em_andamento"
    # ADR-095: enquanto uma distribuição da automação anda, não começa outra (nem com as mesmas máquinas).
    outra = cliente.post(f"{API}/distribuicoes", json={"versao_id": versao.version_id, "maquinas": [c.machine_id],
                                                      "confirmado": True})
    assert outra.status_code == 409 and outra.json()["error"]["code"] == "DISTRIBUICAO_EM_ANDAMENTO"
    # A recusa diz qual distribuição está andando: a tela leva para a aba Distribuição.
    assert outra.json()["error"]["details"]["distribuicao_id"] == detalhe["id"]
    previa = cliente.get(f"{API}/distribuicoes/previa", params={"versao_id": versao.version_id}).json()
    assert {m["id"]: m["em_distribuicao"] for m in previa["maquinas"]}[c.machine_id] == {
        "distribuicao_id": detalhe["id"], "estado": "na_fila"}


def test_andamento_move_as_linhas_e_a_vaga_liberada_admite_a_proxima(cliente, sessao) -> None:
    _definir_limite(sessao, "distribuicao.simultaneas", 2)
    versao = _versao(sessao, programas=["excel"])
    a, _ = _maquina(cliente, sessao)
    b, _ = _maquina(cliente, sessao)
    c, _ = _maquina(cliente, sessao)
    for ag in (a, b, c):
        _inventario(sessao, ag)
    detalhe = _criar(cliente, versao, [a.machine_id, b.machine_id, c.machine_id])
    dist_id = detalhe["id"]
    revisao_a, revisao_b = _revisao(sessao, a.machine_id), _revisao(sessao, b.machine_id)

    item = {"key": versao.chave, "version": "1.0.0"}
    _andamento(sessao, a, revisao_a - 1, [{**item, "state": "falhou", "error_code": "SIGNATURE_INVALID"}])  # revisão velha
    assert _por_maquina(_detalhe(cliente, dist_id))[a.machine_id]["estado"] == "enviada"
    _andamento(sessao, a, revisao_a, [{**item, "state": "baixando", "progresso": 40}])
    linha = _por_maquina(_detalhe(cliente, dist_id))[a.machine_id]
    assert (linha["estado"], linha["progresso"]) == ("baixando", 40)
    _andamento(sessao, a, revisao_a, [{**item, "state": "baixando", "progresso": 80}])
    _andamento(sessao, a, revisao_a, [{**item, "state": "verificando"}])
    _andamento(sessao, a, revisao_a, [{**item, "state": "preparando"}])
    assert _por_maquina(_detalhe(cliente, dist_id))[c.machine_id]["estado"] == "na_fila"  # sem vaga ainda
    _andamento(sessao, a, revisao_a, [{**item, "state": "ok"}])

    linhas = _por_maquina(_detalhe(cliente, dist_id))
    assert linhas[a.machine_id]["estado"] == "pronta" and linhas[a.machine_id]["terminado_em"]
    assert [h["estado"] for h in linhas[a.machine_id]["historico"]] == [
        "na_fila", "enviada", "baixando", "verificando", "preparando", "pronta"]
    assert linhas[c.machine_id]["estado"] == "enviada"  # a vaga liberada admitiu a próxima

    motivos = [{"requisito": "excel >=16", "detalhe": "Não achado."}, {"requisito": "sefaz:443", "detalhe": "Sem conexão em 5 s."}]
    _andamento(sessao, b, revisao_b, [{**item, "state": "nao_atende", "motivos": motivos}])
    _andamento(sessao, c, _revisao(sessao, c.machine_id), [{**item, "state": "falhou", "error_code": "DOWNLOAD_FAILED"}])
    final = _detalhe(cliente, dist_id)
    linhas = _por_maquina(final)
    assert linhas[b.machine_id]["estado"] == "nao_atende" and linhas[b.machine_id]["motivos"] == motivos
    assert linhas[b.machine_id]["historico"][-1]["detalhe"] == "Não atende: excel >=16; sefaz:443"
    assert linhas[c.machine_id]["estado"] == "falhou" and linhas[c.machine_id]["erro_codigo"] == "DOWNLOAD_FAILED"
    assert "DOWNLOAD_FAILED" in linhas[c.machine_id]["erro"]
    assert final["situacao"] == "com_problemas"
    assert final["contagem"] == {"pronta": 1, "nao_atende": 1, "falhou": 1}


def test_tentar_de_novo(cliente, sessao) -> None:
    versao = _versao(sessao, compatibilidade={"arquiteturas": ["x64"]})
    a, _ = _maquina(cliente, sessao)
    bloqueada, _ = _maquina(cliente, sessao)
    _inventario(sessao, a)
    _inventario(sessao, bloqueada, arquitetura="arm64")
    detalhe = _criar(cliente, versao, [a.machine_id, bloqueada.machine_id])
    dist_id = detalhe["id"]
    rota = f"{API}/distribuicoes/{dist_id}/maquinas"
    assert cliente.post(f"{rota}/{a.machine_id}/tentar-de-novo").status_code == 409  # ainda enviada

    revisao = _revisao(sessao, a.machine_id)
    _andamento(sessao, a, revisao, [{"key": versao.chave, "version": "1.0.0", "state": "nao_atende",
                                     "motivos": [{"requisito": "excel", "detalhe": "Não achado."}]}])
    de_novo = cliente.post(f"{rota}/{a.machine_id}/tentar-de-novo")
    assert de_novo.status_code == 200, de_novo.text
    linha = _por_maquina(de_novo.json())[a.machine_id]
    # Na fila e já admitida de novo, com uma revisão nova do estado desejado (o documento é o mesmo).
    assert linha["estado"] == "enviada" and linha["motivos"] == [] and linha["erro"] is None
    assert [h["estado"] for h in linha["historico"]][-3:] == ["nao_atende", "na_fila", "enviada"]
    assert _revisao(sessao, a.machine_id) == revisao + 1

    continua = cliente.post(f"{rota}/{bloqueada.machine_id}/tentar-de-novo")
    assert continua.status_code == 409 and continua.json()["error"]["code"] == "MAQUINA_INCOMPATIVEL"
    assert continua.json()["error"]["details"]["motivos"][0]["requisito"] == "arquitetura"
    _inventario(sessao, bloqueada, arquitetura="x64")  # a máquina mudou
    liberada = cliente.post(f"{rota}/{bloqueada.machine_id}/tentar-de-novo")
    assert liberada.status_code == 200, liberada.text
    assert _por_maquina(liberada.json())[bloqueada.machine_id]["estado"] == "enviada"
    assert cliente.post(f"{rota}/mch_nao_esta/tentar-de-novo").status_code == 404


def test_cancelar_tira_da_fila_e_quem_ja_foi_segue(cliente, sessao) -> None:
    _definir_limite(sessao, "distribuicao.simultaneas", 1)
    versao = _versao(sessao)
    a, _ = _maquina(cliente, sessao)
    b, _ = _maquina(cliente, sessao)
    c, _ = _maquina(cliente, sessao)
    for ag in (a, b, c):
        _inventario(sessao, ag)
    detalhe = _criar(cliente, versao, [a.machine_id, b.machine_id, c.machine_id])
    dist_id = detalhe["id"]
    assert detalhe["contagem"] == {"enviada": 1, "na_fila": 2}

    cancelada = cliente.post(f"{API}/distribuicoes/{dist_id}/cancelar")
    assert cancelada.status_code == 200, cancelada.text
    corpo = cancelada.json()
    assert corpo["relatorio"]["canceladas"] == 2 and corpo["relatorio"]["seguem"] == 1
    assert "seguem até o fim" in corpo["relatorio"]["mensagem"]
    assert corpo["situacao"] == "cancelada" and corpo["contagem"] == {"enviada": 1, "cancelada": 2}
    assert cliente.post(f"{API}/distribuicoes/{dist_id}/cancelar").status_code == 409
    assert _auditoria(sessao, "distribuicao.cancelada", dist_id)[0]["canceladas"] == 2
    enviada = next(m for m in corpo["maquinas"] if m["estado"] == "enviada")["maquina_id"]
    cancelada_id = next(m for m in corpo["maquinas"] if m["estado"] == "cancelada")["maquina_id"]
    assert cliente.post(f"{API}/distribuicoes/{dist_id}/maquinas/{cancelada_id}/tentar-de-novo").status_code == 409

    # A que já foi continua: o andamento dela chega até pronta.
    ag = next(x for x in (a, b, c) if x.machine_id == enviada)
    _andamento(sessao, ag, _revisao(sessao, ag.machine_id), [{"key": versao.chave, "version": "1.0.0", "state": "ok"}])
    final = _detalhe(cliente, dist_id)
    assert _por_maquina(final)[enviada]["estado"] == "pronta" and final["situacao"] == "cancelada"


def test_maquina_que_caiu_libera_a_vaga_e_versao_que_saiu_da_maquina_termina(cliente, sessao) -> None:
    from modules.fleet.infrastructure.distribuicoes import admitir_na_fila

    _definir_limite(sessao, "distribuicao.simultaneas", 2)
    versao = _versao(sessao)
    a, _ = _maquina(cliente, sessao)
    b, _ = _maquina(cliente, sessao)
    c, _ = _maquina(cliente, sessao)
    for ag in (a, b, c):
        _inventario(sessao, ag)
    dist_id = _criar(cliente, versao, [a.machine_id, b.machine_id, c.machine_id])["id"]
    assert _detalhe(cliente, dist_id)["contagem"] == {"enviada": 2, "na_fila": 1}

    # O Agent de "a" caiu no meio: a vaga dele vai para "c" (quando voltar, "a" continua de onde parou).
    sessao.execute(text("UPDATE agents SET connectivity_status = 'disconnected' WHERE id = :a"), {"a": a.agent_id})
    sessao.commit()
    assert admitir_na_fila(sessao) == 1
    linhas = _por_maquina(_detalhe(cliente, dist_id))
    assert {m: linhas[m]["estado"] for m in linhas} == {a.machine_id: "enviada", b.machine_id: "enviada",
                                                        c.machine_id: "enviada"}

    # Alguém tirou "b" nos destinos da versão: o Agent não conta mais nada dela, e a linha não segura a vaga.
    sessao.execute(text("DELETE FROM preparos_de_automacao WHERE machine_id = :m AND automation_version_id = :v"),
                   {"m": b.machine_id, "v": versao.version_id})
    sessao.commit()
    admitir_na_fila(sessao)
    linha_b = _por_maquina(_detalhe(cliente, dist_id))[b.machine_id]
    assert (linha_b["estado"], linha_b["erro_codigo"]) == ("falhou", "RETIRADA_DOS_DESTINOS")
    assert linha_b["historico"][-1]["detalhe"] == linha_b["erro"]

    # A automação ficou inativa: a versão sai do estado desejado das outras (mesmo da que está desconectada).
    sessao.execute(text("UPDATE automations SET is_active = false WHERE id = :a"), {"a": versao.automation_id})
    sessao.commit()
    admitir_na_fila(sessao)
    final = _detalhe(cliente, dist_id)
    linhas = _por_maquina(final)
    assert {m: (linhas[m]["estado"], linhas[m]["erro_codigo"]) for m in (a.machine_id, c.machine_id)} == {
        a.machine_id: ("falhou", "VERSAO_INDISPONIVEL"), c.machine_id: ("falhou", "VERSAO_INDISPONIVEL")}
    assert final["situacao"] == "com_problemas"


# --------------------------------------------------------------------------- estado desejado e download


def test_estado_desejado_leva_requisitos_so_de_quem_declara_e_cabe_no_contrato(cliente, sessao) -> None:
    com = _versao(sessao, programas=["excel", {"id": "sem-catalogo", "obrigatorio": False}],
                  acessos=["https://sefaz.rs.gov.br"], modo="tela")
    sem = _versao(sessao)
    ag, _ = _maquina(cliente, sessao)
    _inventario(sessao, ag)
    _criar(cliente, com, [ag.machine_id])
    _criar(cliente, sem, [ag.machine_id])
    payload = _ultimo_estado_desejado(sessao, ag.agent_id)
    assert validate_document(ESTADO_DESEJADO, payload) is None
    itens = {i["key"]: i for i in payload["automations"]}
    assert "requisitos" not in itens[sem.chave]
    assert itens[com.chave]["requisitos"] == {
        "modo": "tela",
        "programas": [{"chave": "excel", "nome": "Microsoft Excel", "obrigatorio": True,
                       "regras": [{"tipo": "executavel", "padrao": "excel.exe"}]},
                      {"chave": "sem-catalogo", "obrigatorio": False, "regras": []}],
        "acessos": ["https://sefaz.rs.gov.br"],
    }
    envelope = {"protocol_version": "1.0", "message_id": "msg_x", "message_type": "agent.desired_state",
                "sent_at": _agora(), "agent_id": ag.agent_id, "agent_instance_id": ag.instance_id, "payload": payload}
    tamanho = len(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert tamanho < catalog().message_byte_limit("agent.desired_state")


def test_requisitos_que_nao_cabem_ficam_para_as_versoes_prontas(sessao) -> None:
    """Com o orçamento apertado, os requisitos vão primeiro para a versão que a máquina ainda não contou pronta."""
    from modules.fleet.infrastructure import preparos

    pronta = _versao(sessao, programas=["excel"])
    pendente = _versao(sessao, programas=["excel"])
    machine_id = novo("mch")
    sessao.execute(text("INSERT INTO machines (id, name) VALUES (:i, :i)"), {"i": machine_id})
    for versao in (pronta, pendente):
        sessao.execute(text("INSERT INTO preparos_de_automacao (machine_id, automation_version_id, python) VALUES (:m, :v, :p)"),
                       {"m": machine_id, "v": versao.version_id, "p": PYTHON})
    sessao.execute(text("INSERT INTO estados_desejados (machine_id, revisao, documento, emitido_em, andamento)"
                        " VALUES (:m, 1, '{}'::jsonb, now(), CAST(:a AS jsonb))"),
                   {"m": machine_id, "a": json.dumps({"revision_target": 1, "items": [
                       {"kind": "automation", "key": pronta.chave, "version": "1.0.0", "state": "ok"}]})})
    sessao.commit()
    automacoes, _ = preparos.itens_desejados(sessao, machine_id)
    assert all("requisitos" in i for i in automacoes)
    original = preparos.FOLGA_DO_ESTADO_DESEJADO
    try:
        sobra = catalog().message_byte_limit("agent.desired_state") - original
        uso = len(json.dumps([{k: v for k, v in i.items() if k != "requisitos"} for i in automacoes],
                             separators=(",", ":")).encode()) + len(b'[{"key":"python","version":"3.12.10"}]')
        um = len(json.dumps({"requisitos": automacoes[0]["requisitos"]}, ensure_ascii=False, separators=(",", ":")).encode())
        preparos.FOLGA_DO_ESTADO_DESEJADO = original + (sobra - uso - um)  # cabe só um
        apertado, _ = preparos.itens_desejados(sessao, machine_id)
    finally:
        preparos.FOLGA_DO_ESTADO_DESEJADO = original
    com_requisitos = {i["key"] for i in apertado if "requisitos" in i}
    assert com_requisitos == {pendente.chave}
    assert [i["key"] for i in apertado] == [i["key"] for i in automacoes]  # a ordem não muda


def test_download_do_pacote_aceita_range_e_nunca_redireciona(cliente, sessao) -> None:
    versao = _versao(sessao)
    ag, token = _maquina(cliente, sessao)
    _inventario(sessao, ag)
    _criar(cliente, versao, [ag.machine_id])
    rota = f"{API}/agent-gateway/preparos/{versao.chave}/1.0.0/pacote"
    cab = {"Authorization": f"Bearer {token}"}

    inteiro = cliente.get(rota, headers=cab, follow_redirects=False)
    assert inteiro.status_code == 200, inteiro.text
    assert inteiro.content == versao.conteudo and inteiro.headers["X-Content-SHA256"] == versao.sha256
    assert inteiro.headers.get("accept-ranges") == "bytes"

    parte = cliente.get(rota, headers={**cab, "Range": "bytes=10-29"}, follow_redirects=False)
    assert parte.status_code == 206, parte.text
    assert parte.content == versao.conteudo[10:30]
    assert parte.headers["content-range"] == f"bytes 10-29/{len(versao.conteudo)}"
    assert parte.headers["X-Content-SHA256"] == versao.sha256
    resto = cliente.get(rota, headers={**cab, "Range": "bytes=30-"}, follow_redirects=False)
    assert resto.status_code == 206 and parte.content + resto.content == versao.conteudo[10:]

    fora = cliente.get(rota, headers={**cab, "Range": f"bytes={len(versao.conteudo) + 10}-"}, follow_redirects=False)
    assert fora.status_code == 416  # o Content-Range da recusa é o do Starlette: */<tamanho>
    assert fora.headers["content-range"].endswith(f"*/{len(versao.conteudo)}")


# --------------------------------------------------------------------------- a distribuição aberta (ADR-095)


def test_distribuicao_aberta_do_rascunho_ao_encerramento(cliente, sessao) -> None:
    """A aba temporária: o rascunho guardado no Portal, a distribuição andando (sem outra junto), tentar de novo só as
    que falharam, encerrar a com pendências e o aviso consolidado do resultado."""
    from modules.telemetry.infrastructure.adapters.notificacoes import build_detectar

    versao = _versao(sessao)
    outra_versao = _versao(sessao)
    a, _ = _maquina(cliente, sessao)
    b, _ = _maquina(cliente, sessao)
    for ag in (a, b):
        _inventario(sessao, ag)
    aid = versao.automation_id
    rota = f"{API}/automations/{aid}/distribuicao-aberta"
    assert cliente.get(rota).json() == {"aberta": None}

    # em configuração: guardado no Portal, volta igual depois (outra sessão, outro dia)
    guardado = cliente.put(f"{rota}/rascunho", json={"versao_id": versao.version_id, "maquinas": [a.machine_id],
                                                    "filtros": {"busca": "FIS"}, "etapa": "confirmacao"})
    assert guardado.status_code == 200, guardado.text
    lida = cliente.get(rota).json()
    assert lida["aberta"]["tipo"] == "configuracao" and lida["aberta"]["total"] == 1
    assert lida["rascunho"]["maquinas"] == [a.machine_id] and lida["rascunho"]["filtros"] == {"busca": "FIS"}
    assert lida["rascunho"]["etapa"] == "confirmacao"
    indicador = {d["automation_id"]: d for d in cliente.get(f"{API}/distribuicoes/abertas").json()}
    assert indicador[aid]["tipo"] == "configuracao"
    assert cliente.put(f"{rota}/rascunho", json={"versao_id": versao.version_id, "etapa": "outra"}).status_code == 422
    assert cliente.put(f"{rota}/rascunho", json={"versao_id": outra_versao.version_id}).status_code == 422  # de outra automação

    # confirmada: o rascunho sai e a distribuição anda no Portal
    detalhe = _criar(cliente, versao, [a.machine_id, b.machine_id])
    dist_id = detalhe["id"]
    andando = cliente.get(rota).json()
    assert andando["aberta"]["tipo"] == "distribuindo" and andando["aberta"]["total"] == 2
    assert andando["distribuicao"]["id"] == dist_id and "rascunho" not in andando
    recusa = cliente.put(f"{rota}/rascunho", json={"versao_id": versao.version_id, "maquinas": [b.machine_id]})
    assert recusa.status_code == 409 and recusa.json()["error"]["code"] == "DISTRIBUICAO_EM_ANDAMENTO"
    assert cliente.post(f"{API}/distribuicoes/{dist_id}/encerrar").status_code == 409  # ainda andando

    item = {"key": versao.chave, "version": "1.0.0"}
    revisao_a = _revisao(sessao, a.machine_id)
    _andamento(sessao, a, revisao_a, [{**item, "state": "ok"}])
    _andamento(sessao, b, _revisao(sessao, b.machine_id), [{**item, "state": "falhou", "error_code": "DOWNLOAD_FAILED"}])
    pendente = cliente.get(rota).json()["aberta"]
    assert (pendente["tipo"], pendente["prontas"], pendente["falhas"]) == ("pendencias", 1, 1)

    # o aviso consolidado: um só, para quem distribuiu (o padrão é "iniciadas por mim"), com o link da aba
    detector = build_detectar(sessao)
    detector.execute()
    aviso = sessao.execute(text("SELECT id, titulo, texto, link FROM notifications WHERE chave = :c"),
                           {"c": f"distribuicao:{dist_id}:com_problemas:1"}).one()
    assert aviso.texto == "1 máquina atualizada. 1 máquina apresentou falha." and aviso.link.endswith("#distribuicao")
    assert aviso.titulo.endswith("— v1.0.0") and dist_id not in aviso.texto
    assert sessao.execute(text("SELECT user_id FROM notification_deliveries WHERE notification_id = :n"),
                          {"n": aviso.id}).scalars().all() == [1]
    assert build_detectar(sessao).execute()["ocorrencias"] == 0  # nada repetido

    # tentar de novo: só a que falhou volta; a pronta não recebe de novo
    de_novo = cliente.post(f"{API}/distribuicoes/{dist_id}/tentar-de-novo")
    assert de_novo.status_code == 200, de_novo.text
    linhas = _por_maquina(de_novo.json())
    assert linhas[b.machine_id]["estado"] == "enviada" and linhas[a.machine_id]["estado"] == "pronta"
    assert _revisao(sessao, a.machine_id) == revisao_a and de_novo.json()["recusadas"] == {}
    assert cliente.get(rota).json()["aberta"]["tipo"] == "distribuindo"

    # falhou de novo: encerrar fecha a aba e o indicador
    _andamento(sessao, b, _revisao(sessao, b.machine_id), [{**item, "state": "falhou", "error_code": "DOWNLOAD_FAILED"}])
    assert cliente.get(rota).json()["aberta"]["tipo"] == "pendencias"
    assert cliente.post(f"{API}/distribuicoes/{dist_id}/encerrar").status_code == 200
    assert cliente.get(rota).json() == {"aberta": None}
    assert aid not in {d["automation_id"] for d in cliente.get(f"{API}/distribuicoes/abertas").json()}
    assert cliente.get(f"{API}/distribuicoes/{dist_id}").status_code == 200  # o registro técnico continua

    # um rascunho descartado também fecha a aba
    assert cliente.put(f"{rota}/rascunho", json={"versao_id": versao.version_id}).status_code == 200
    assert cliente.delete(f"{rota}/rascunho").json() == {"descartado": True}
    assert cliente.get(rota).json() == {"aberta": None}


def test_quem_nao_distribui_nao_ve_a_distribuicao_aberta(cliente, sessao) -> None:
    versao = _versao(sessao)
    rota = f"{API}/automations/{versao.automation_id}/distribuicao-aberta"
    assert cliente.put(f"{rota}/rascunho", json={"versao_id": versao.version_id}).status_code == 200
    _, email = _pessoa(sessao)
    with com_login(cliente, email) as cab:
        assert cliente.get(rota, headers=cab).json() == {"aberta": None}
        assert cliente.get(f"{API}/distribuicoes/abertas", headers=cab).json() == []
        assert cliente.put(f"{rota}/rascunho", json={"versao_id": versao.version_id}, headers=cab).status_code == 403
