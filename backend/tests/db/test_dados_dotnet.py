"""Dados das automações (ADR-071/072, ``contracts/dados/v1``) de ponta a ponta, com as peças de verdade.

Portal de verdade (``tests/db/portal_real.py``), dois núcleos .NET de verdade (``agent/src``) neste PC, cada um com a
sua pasta de dados e a porta de transferência 0 (só na volta da própria máquina, porta escolhida pelo sistema), e um host
de sessão por máquina na conta de quem roda os testes (como em ``test_agent_execucao_dotnet.py``). A automação é Python,
contrato 1.3, com ``persistencia`` SQLite (``dados/base.db``) e as rotinas ``portal_automacoes.dados.padrao``, num pacote
assinado pela cadeia de teste com as wheels do SDK (e o PyYAML, que o SDK usa para ler o ``automation.yaml``). As rotinas
rodam no venv da versão instalada, pelo host de sessão; o arquivo SQLite é de verdade e a transferência entre os dois
Agents é TLS de verdade na volta (127.0.0.1).

Tudo o que a pessoa faz vai pela API HTTPS do Portal, como um administrador logado. O que o teste prova:

1. Distribuída às duas máquinas, a versão fica instalada (venv pronto) e espera os dados; a primeira é a principal e a
   segunda, cópia.
2. ``inicializar`` na principal: a identidade gravada no SQLite é a do conjunto no Portal; a estrutura é a 1.
3. ``backup`` com teste: o backup registrado no Portal tem o tamanho e o SHA-256 do arquivo de verdade na pasta da
   principal, e o teste da restauração passou.
4. ``copiar`` para a segunda: as mesmas linhas, outra identidade; o arquivo da origem não muda; os temporários somem.
5. Transferência interrompida (o núcleo do destino cai no meio e a pessoa cancela): a recuperação desbloqueia a origem,
   apaga os temporários nas duas pontas quando o destino volta, e a principal não muda.
6. Execução barrada pelos dados: com a transferência em andamento, o pedido é recusado (422) e a oferta da execução
   pedida antes é recusada por um núcleo de verdade com ``DADOS_BLOQUEADOS``.
7. ``transferir_principal`` para a segunda: ela vira a principal com a identidade oficial dentro do SQLite, a primeira
   fica ``antiga_principal`` protegida, o arquivo dela continua lá sem mudar, os temporários somem; o destino rodou os
   testes de prontidão entre o ``validar`` e a troca (passo 6 do contrato); a execução que esperava roda na nova
   principal e lê as linhas com a identidade oficial; a antiga principal continua no ar e não recebe oferta (a
   automação com dados executa só na principal).
8. Nenhum conteúdo dos dados no Portal: as tabelas dos dados não têm coluna binária, nenhuma linha delas (nem os
   comandos ao Agent) leva o texto das linhas do banco, e o token da transferência some no fim.

Rodar só este arquivo (em ``backend/``)::

    .venv\\Scripts\\python.exe -m pytest -q -p no:cacheprovider -W ignore tests/db/test_dados_dotnet.py -s
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from tests.db.semente import novo, ofertar_agora
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_dotnet import esperar, gestor, nucleo_exe  # noqa: F401 - fixtures
from tests.db.test_agent_execucao_dotnet import (  # noqa: F401 - fixtures
    Maquina,
    _administrador,
    _logs,
    _pacote_python,
    _so_as_maquinas_do_cenario,
    python_assinado,
    sessao_exe,
    wheels_do_sdk,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32" or shutil.which("dotnet") is None,
                                reason="o Agent .NET é só para Windows e precisa do SDK do .NET")

REPOSITORIO = Path(__file__).resolve().parents[3]
ABERTAS = ("em_andamento", "recuperando")
TABELAS_DOS_DADOS = ("conjuntos_de_dados", "maquinas_do_conjunto", "operacoes_de_dados", "backups_de_dados")

RODAR_PY = """import os
import sqlite3

from portal_automacoes import Automacao


def main() -> None:
    banco = os.path.join(os.environ["PORTAL_PASTA_DE_DADOS"], "dados", "base.db")
    with Automacao.conectar(versao_automacao="1.0.0") as a:
        with a.etapa("iniciar"):
            conexao = sqlite3.connect(banco)
            try:
                linhas = conexao.execute("SELECT count(*) FROM empresas").fetchone()[0]
                identidade = conexao.execute(
                    "SELECT valor FROM portal_conjunto_de_dados WHERE chave = 'identidade'").fetchone()[0]
            finally:
                conexao.close()
            a.log(f"linhas={linhas} identidade={identidade} conjunto={os.environ.get('PORTAL_CONJUNTO_DE_DADOS')}"
                  f" ambiente={os.environ.get('AMBIENTE')} saida={os.environ.get('PASTA_SAIDA')}"
                  f" token_ok={os.environ.get('API_TOKEN') == 'tk-123'}")


if __name__ == "__main__":
    main()
"""


# ------------------------------------------------------------------------------------------- a versão com dados

@pytest.fixture(scope="session")
def wheels_com_yaml(wheels_do_sdk, tmp_path_factory) -> Path:
    """As wheels do SDK e o PyYAML (extra ``direto``): o SDK lê o ``automation.yaml`` nas rotinas e nos testes de
    prontidão do contrato 1.3."""
    pasta = tmp_path_factory.mktemp("wheels_com_yaml")
    for wheel in wheels_do_sdk.glob("*.whl"):
        shutil.copy2(wheel, pasta / wheel.name)
    resultado = subprocess.run([sys.executable, "-m", "pip", "wheel", "pyyaml>=6", "-w", str(pasta), "--no-deps",
                                "--disable-pip-version-check", "-q"], capture_output=True, text=True, timeout=600)
    if resultado.returncode != 0 or not list(pasta.glob("pyyaml-*.whl")) and not list(pasta.glob("PyYAML-*.whl")):
        pytest.skip(f"não deu para montar a wheel do PyYAML (PyPI ou cache do pip): {resultado.stderr[-500:]}")
    return pasta


def _manifesto(chave: str, versao: str = "1.0.0") -> dict[str, Any]:
    return {
        "schema_version": "1.3",
        "automation": {"id": chave, "name": f"Dados de ponta a ponta {chave[-8:]}", "version": versao},
        "runtime": {"id": "python-desktop", "version": "3.12"},
        "entrypoint": {"type": "python-module", "module": "dados_teste"},
        "execution": {"mode": "segundo_plano", "timeout_seconds": 600},
        "sdk": {"minimo": "0.13.0"},
        "etapas": [{"chave": "iniciar", "nome": "Iniciar", "por_item": False}],
        "ambiente": [],
        "persistencia": {"tipo": "banco_local", "tecnologia": "sqlite", "estrutura": 1, "arquivos": ["dados/base.db"],
                         "capacidades": {"backup": True, "restauracao": True, "migracao": True}},
        "manutencao": {r: f"portal_automacoes.dados.padrao:{r}"
                       for r in ("validar", "inicializar", "backup", "restaurar", "migrar")},
    }


def _versao_com_dados(sessao, wheels: Path, python: str, *, chave: str | None = None, automation_id: int | None = None,
                      versao: str = "1.0.0", requisitos: dict[str, Any] | None = None) -> tuple[int, int, str]:
    """Versão publicada (contrato 1.3, SQLite) com o pacote de verdade assinado pela cadeia de teste. O pacote leva o
    ``automation.yaml``, a descrição ``.portal/automacao.json`` (o que o Portal põe ao publicar: o Agent lê dela as
    rotinas e a estrutura), o módulo, o ``.python-version``, o ``requirements.txt`` com hashes e as wheels.
    Devolve ``(automation_id, version_id, chave)``."""
    from infrastructure.storage import get_package_storage
    from modules.catalog.domain.manifest import parse_automation_manifest
    from modules.shared.infrastructure.contracts import validate_document
    from tests.db.confianca_de_teste import assinar_versao

    sufixo = uuid.uuid4().hex[:8]
    chave = chave or f"dados-dotnet-{sufixo}"
    manifesto = _manifesto(chave, versao)
    erro = validate_document("manifests/automation-manifest.schema.json", manifesto)
    assert erro is None, erro
    arquivos = {nome: dados for nome, dados in _pacote_python(wheels, python).items() if not nome.startswith("eco_teste/")}
    arquivos.update({
        "automation.yaml": json.dumps(manifesto, ensure_ascii=False, indent=2).encode("utf-8"),
        ".portal/automacao.json": json.dumps(manifesto, ensure_ascii=False).encode("utf-8"),
        "dados_teste/__init__.py": b"",
        "dados_teste/__main__.py": RODAR_PY.encode("utf-8"),
    })
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", compression=zipfile.ZIP_DEFLATED) as zip_:
        for nome, dados in sorted(arquivos.items()):
            zip_.writestr(nome, dados)
    conteudo = memoria.getvalue()
    sha256 = hashlib.sha256(conteudo).hexdigest()

    if automation_id is None:
        categoria = sessao.execute(text("INSERT INTO categories (name, slug, is_active) VALUES (:n, :s, true) RETURNING id"),
                                   {"n": f"Dados {sufixo}", "s": f"dados-{sufixo}"}).scalar_one()
        automation_id = sessao.execute(text(
            "INSERT INTO automations (name, slug, key, category_id, executor_type, default_priority, timeout_seconds,"
            " max_retries, is_active, status) VALUES (:n, :s, :k, :c, 'agent', 'normal', 3600, 0, true, 'active') RETURNING id"),
            {"n": manifesto["automation"]["name"], "s": chave, "k": chave, "c": categoria}).scalar_one()
    version_id = sessao.execute(text(
        "INSERT INTO automation_versions (automation_id, version, manifest, runtime_id, entrypoint_type, entrypoint,"
        " artifact_bucket, artifact_object_key, artifact_size, artifact_sha256, status, published_at, requisitos)"
        " VALUES (:a, :ver, CAST(:m AS jsonb), 'python-desktop', 'python-module', CAST(:e AS jsonb), 'local', 'x', :n,"
        " :h, 'published', now(), CAST(:r AS jsonb)) RETURNING id"),
        {"a": automation_id, "ver": versao, "m": json.dumps(manifesto), "e": json.dumps(manifesto["entrypoint"]),
         "n": len(conteudo), "h": sha256, "r": json.dumps(requisitos) if requisitos else None}).scalar_one()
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
    # Como a publicação guarda: o manifesto cru na versão e o normalizado (o que o despacho lê) no registro do manifesto.
    normalizado, resultado = parse_automation_manifest(json.dumps(manifesto))
    assert resultado.is_valid, resultado.errors
    manifest_id = str(uuid.uuid4())
    sessao.execute(text(
        "INSERT INTO automation_manifests (id, automation_version_id, schema_version, raw_content, normalized_content,"
        " content_hash, validation_status, validator_version)"
        " VALUES (:i, :v, '1.3', :r, CAST(:n AS jsonb), :h, 'valid', 'catalog-v1')"),
        {"i": manifest_id, "v": version_id, "r": json.dumps(manifesto), "n": json.dumps(normalizado.normalized),
         "h": normalizado.content_hash})
    sessao.execute(text("UPDATE automation_versions SET manifest_id = :m WHERE id = :v"), {"m": manifest_id, "v": version_id})
    sessao.commit()
    caminho = get_package_storage().open_local_path("local", f"{objeto}.zip")
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    assinar_versao(sessao, version_id, conteudo)
    return automation_id, version_id, chave


# ------------------------------------------------------------------------------------------- apoios

def _machine_id(sessao, maquina: Maquina) -> str:
    sessao.expire_all()
    return sessao.scalar(text("SELECT machine_id FROM agents WHERE id = :a"), {"a": maquina.nucleo.status()["agent_id"]})


def _distribuir(sessao, version_id: int, maquinas: list[Maquina], python: str) -> None:
    """Os vínculos da versão às máquinas e o estado desejado novo, como a distribuição faz."""
    from modules.fleet.infrastructure.preparos import gravar_destinos
    from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado

    ids = [_machine_id(sessao, m) for m in maquinas]
    gravar_destinos(sessao, version_id, ids, python=python)
    desejado = montar_estado_desejado(sessao)
    for machine_id in ids:
        desejado.atualizar(machine_id)
    sessao.commit()
    avisar(desejado.agents_avisar)


def _diagnostico(sessao, maquina: Maquina) -> str:
    """Os comandos que o Portal guardou para o Agent e o andamento do estado desejado (quando a versão não chega)."""
    sessao.expire_all()
    agent_id = maquina.nucleo.status().get("agent_id")
    comandos = sessao.execute(text("SELECT message_type, status, payload FROM agent_commands WHERE agent_id = :a"
                                   " ORDER BY command_sequence"), {"a": agent_id}).all()
    estado = sessao.execute(text("SELECT revisao, andamento FROM estados_desejados WHERE machine_id ="
                                 " (SELECT machine_id FROM agents WHERE id = :a)"), {"a": agent_id}).first()
    linhas = [f"{tipo} {situacao} {json.dumps(payload, ensure_ascii=False)[:1500]}" for tipo, situacao, payload in comandos]
    return "comandos:\n" + "\n".join(linhas) + f"\nestado desejado: {estado}"


def _eventos(maquina: Maquina) -> list[str]:
    return [e["evento"] for e in maquina.nucleo.eventos_do_log()]


def _pasta_dos_dados(maquina: Maquina, chave: str) -> Path:
    """``dados-das-automacoes\\<chave>`` (``PastasDoServico``: no topo, ou em ``estado\\pastas`` quando o topo recusa)."""
    for raiz in (maquina.dados / "dados-das-automacoes", maquina.dados / "estado" / "pastas" / "dados-das-automacoes"):
        if raiz.is_dir():
            return raiz / chave
    return maquina.dados / "dados-das-automacoes" / chave


def _banco(maquina: Maquina, chave: str) -> Path:
    return _pasta_dos_dados(maquina, chave) / "dados" / "base.db"


def _sha256(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def _ler_banco(caminho: Path) -> dict[str, Any]:
    """A marca e as linhas, numa conexão só de leitura (não mexe no arquivo)."""
    conexao = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        marca = dict(conexao.execute("SELECT chave, valor FROM portal_conjunto_de_dados").fetchall())
        versao = conexao.execute("PRAGMA user_version").fetchone()[0]
        tem = conexao.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'empresas'").fetchone()
        linhas = conexao.execute("SELECT codigo, nome FROM empresas ORDER BY codigo").fetchall() if tem else []
    finally:
        conexao.close()
    return {"identidade": marca.get("identidade"), "estrutura": marca.get("estrutura"), "user_version": versao,
            "linhas": [tuple(linha) for linha in linhas]}


def _gravar_linhas(caminho: Path, linhas: list[tuple[str, str]]) -> None:
    conexao = sqlite3.connect(str(caminho))
    try:
        conexao.execute("CREATE TABLE empresas (codigo TEXT PRIMARY KEY, nome TEXT NOT NULL)")
        conexao.executemany("INSERT INTO empresas (codigo, nome) VALUES (?, ?)", linhas)
        conexao.commit()
    finally:
        conexao.close()


def _dados(adm, automation_id: int) -> dict[str, Any]:
    resposta = adm.get(f"/api/v1/automations/{automation_id}/dados")
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _maquina_no_conjunto(dados: dict[str, Any], machine_id: str) -> dict[str, Any]:
    return next(m for m in dados["maquinas"] if m["id"] == machine_id)


def _operacao(adm, automation_id: int, operacao_id: str) -> dict[str, Any]:
    return next(o for o in _dados(adm, automation_id)["operacoes"] if o["id"] == operacao_id)


def _passos(operacao: dict[str, Any]) -> str:
    return "\n".join(f"  {p['chave']:<24} {p['onde']:<8} {p['estado']:<12} {p.get('codigo') or ''} {p.get('detalhe') or ''}"
                     for p in operacao["passos"])


def _iniciar(adm, automation_id: int, corpo: dict[str, Any]) -> dict[str, Any]:
    resposta = adm.post(f"/api/v1/automations/{automation_id}/dados/operacoes", json=corpo)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


def _esperar_fim(adm, automation_id: int, operacao_id: str, maquinas: list[Maquina], timeout: float = 300) -> dict[str, Any]:
    def terminou() -> dict[str, Any] | None:
        operacao = _operacao(adm, automation_id, operacao_id)
        return operacao if operacao["estado"] not in ABERTAS else None

    def mensagem() -> str:
        operacao = _operacao(adm, automation_id, operacao_id)
        logs = "\n".join(f"--- {m.nome}\n{m.nucleo.final_do_log()}" for m in maquinas)
        return f"a operação {operacao['tipo']} não terminou ({operacao['estado']}):\n{_passos(operacao)}\n{logs}"

    return esperar(terminou, timeout, mensagem)


def _operar(adm, automation_id: int, corpo: dict[str, Any], maquinas: list[Maquina], timeout: float = 300) -> dict[str, Any]:
    operacao = _iniciar(adm, automation_id, corpo)
    final = _esperar_fim(adm, automation_id, operacao["id"], maquinas, timeout)
    assert final["estado"] == "concluida", f"{final['tipo']}: {final['estado']} {final['codigo']} {final['erro']}\n{_passos(final)}"
    return final


def _sem_temporarios(maquinas: list[Maquina], operacao_id: str) -> None:
    for maquina in maquinas:
        for raiz in (maquina.dados / "transferencias", maquina.dados / "estado" / "pastas" / "transferencias"):
            assert not (raiz / operacao_id).exists(), f"{maquina.nome}: sobrou {raiz / operacao_id}"


def _bloqueio_local(maquina: Maquina, chave: str) -> Any:
    arquivo = maquina.dados / "estado" / "dados.json"
    if not arquivo.is_file():
        return None
    return (json.loads(arquivo.read_text(encoding="utf-8")).get("bloqueios") or {}).get(chave)


def _ofertas(sessao, execucao: str) -> list[tuple[str | None, str]]:
    sessao.expire_all()
    return [tuple(linha) for linha in sessao.execute(text(
        "SELECT o.rejection_code, o.agent_id FROM execution_offers o JOIN execution_attempts a ON a.id = o.execution_attempt_id"
        " JOIN task_executions t ON t.id = a.task_execution_id WHERE t.execution_id = :e ORDER BY o.offered_at"), {"e": execucao})]


def _decisoes(sessao, execucao: str) -> str:
    """O estado do job e as últimas decisões do despacho (por que nenhuma máquina recebeu a oferta)."""
    sessao.expire_all()
    jobs = sessao.execute(text("SELECT id, status FROM task_executions WHERE execution_id = :e"), {"e": execucao}).all()
    decisoes = sessao.execute(text(
        "SELECT d.status, d.decision_reason, d.candidates FROM dispatch_decisions d JOIN task_executions t"
        " ON t.id = d.task_execution_id WHERE t.execution_id = :e ORDER BY d.created_at DESC LIMIT 2"), {"e": execucao}).all()
    return f"jobs: {jobs}\ndecisões: " + "\n".join(json.dumps([s, r, c], default=str, ensure_ascii=False)[:3000]
                                                   for s, r, c in decisoes)


def _aceita(sessao, execucao: str) -> tuple[str, str] | None:
    sessao.expire_all()
    linha = sessao.execute(text(
        "SELECT a.id, o.agent_id FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
        " JOIN execution_offers o ON o.execution_attempt_id = a.id"
        " WHERE t.execution_id = :e AND o.committed_at IS NOT NULL"), {"e": execucao}).first()
    return (linha[0], linha[1]) if linha else None


def _estado_da_tentativa(sessao, tentativa: str) -> str:
    sessao.expire_all()
    return sessao.scalar(text("SELECT status FROM execution_attempts WHERE id = :a"), {"a": tentativa})


# ------------------------------------------------------------------------------------------- o cenário

def test_dados_sqlite_entre_dois_agents_de_verdade(sessao, portal_real, gestor, nucleo_exe, sessao_exe, raiz_de_teste,
                                                   wheels_com_yaml, python_assinado, tmp_path) -> None:
    from modules.dispatch.api.fila import despachar_agora

    inicio = time.monotonic()
    marca_das_linhas = f"LINHA-SECRETA-{uuid.uuid4().hex}"
    linhas = [("101", f"{marca_das_linhas} Empresa A"), ("102", f"{marca_das_linhas} Empresa B"),
              ("103", f"{marca_das_linhas} Empresa C")]
    automation_id, version_id, chave = _versao_com_dados(sessao, wheels_com_yaml, python_assinado)
    maquinas: list[Maquina] = []
    adm = None
    execucao: str | None = None
    try:
        for nome in ("m1", "m2"):
            maquinas.append(Maquina(nucleo_exe, sessao_exe, portal_real, gestor, tmp_path / nome, raiz_de_teste,
                                    "--porta-de-transferencia", "0"))
        adm = _administrador(portal_real, sessao)

        # 1. Distribuída às duas: venv pronto e a versão esperando os dados (dados:sem_dados) em cada uma.
        _distribuir(sessao, version_id, maquinas, python_assinado)
        for maquina in maquinas:
            esperar(lambda m=maquina: list((m.dados / "ambientes").glob("*.pronto"))
                    and "implantacao.dados_pendentes" in _eventos(m), 600,
                    lambda m=maquina: f"{m.nome} não instalou a versão:\n{m.nucleo.final_do_log()}\n{_diagnostico(sessao, m)}")
        dados = _dados(adm, automation_id)
        assert dados["conjunto"]["tipo"] == "banco_local" and dados["conjunto"]["tecnologia"] == "sqlite"
        oficial = dados["conjunto"]["identidade"]
        por_id = {_machine_id(sessao, m): m for m in maquinas}
        principal_id = dados["conjunto"]["principal"]
        copia_id = next(i for i in por_id if i != principal_id)
        principal, copia = por_id[principal_id], por_id[copia_id]
        assert {m["id"]: m["papel"] for m in dados["maquinas"]} == {principal_id: "principal", copia_id: "copia"}
        assert all(m["versao_instalada"] == "1.0.0" for m in dados["maquinas"])
        print(f"\n1. versão instalada nas duas ({time.monotonic() - inicio:.0f}s): principal {principal.nome}, cópia {copia.nome}")

        # 2. Inicializar na principal: a identidade dentro do SQLite é a do conjunto no Portal.
        _operar(adm, automation_id, {"tipo": "inicializar"}, maquinas)
        banco_principal = _banco(principal, chave)
        lido = _ler_banco(banco_principal)
        assert lido["identidade"] == oficial and lido["estrutura"] == "1" and lido["user_version"] == 1, lido
        dados = _dados(adm, automation_id)
        linha = _maquina_no_conjunto(dados, principal_id)
        assert linha["validacao"] == "ok" and linha["identidade_lida"] == oficial and linha["dados_presentes"] is True
        assert dados["conjunto"]["estrutura"] == 1 and dados["conjunto"]["compatibilidade"] == "ok"
        assert not _banco(copia, chave).exists()
        print(f"2. inicializado: {banco_principal} com a identidade {oficial}")

        # Linhas de verdade no banco da principal (como a automação gravaria).
        _gravar_linhas(banco_principal, linhas)
        assert _ler_banco(banco_principal)["linhas"] == linhas

        # 3. Backup com o teste da restauração: o registro do Portal bate com o arquivo de verdade na principal.
        _operar(adm, automation_id, {"tipo": "backup", "testar": True}, maquinas)
        backup = next(b for b in _dados(adm, automation_id)["backups"] if b["tipo"] == "backup")
        arquivo_do_backup = Path(backup["local"])
        assert arquivo_do_backup.is_file() and arquivo_do_backup.resolve().is_relative_to(principal.dados.resolve()), backup
        assert backup["maquina"] == principal_id and backup["identidade"] == oficial and backup["estrutura"] == 1
        assert backup["tamanho"] == arquivo_do_backup.stat().st_size and backup["sha256"] == _sha256(arquivo_do_backup)
        assert backup["validacao"] == "ok", backup
        assert zipfile.is_zipfile(arquivo_do_backup)
        print(f"3. backup {arquivo_do_backup.name}: {backup['tamanho']} bytes, sha256 {backup['sha256'][:16]}..., teste ok")

        # 4. Cópia para a segunda: as mesmas linhas, outra identidade; a origem não muda; temporários apagados.
        antes = _sha256(banco_principal)
        copiar = _operar(adm, automation_id, {"tipo": "copiar", "destino_id": copia_id}, maquinas)
        assert _sha256(banco_principal) == antes, "a cópia mexeu no banco da origem"
        na_copia = _ler_banco(_banco(copia, chave))
        dados = _dados(adm, automation_id)
        linha = _maquina_no_conjunto(dados, copia_id)
        assert na_copia["linhas"] == linhas, na_copia
        assert na_copia["identidade"] != oficial and na_copia["identidade"] == linha["identidade"], (na_copia, linha)
        assert linha["papel"] == "copia" and linha["validacao"] == "ok" and linha["identidade_lida"] == na_copia["identidade"]
        assert dados["conjunto"]["principal"] == principal_id and dados["conjunto"]["identidade"] == oficial
        _sem_temporarios(maquinas, copiar["id"])
        print(f"4. cópia na {copia.nome}: {len(na_copia['linhas'])} linhas, identidade própria {na_copia['identidade']}")

        # 5. Transferência interrompida: o núcleo do destino cai depois da exportação e a pessoa cancela.
        interrompida = _iniciar(adm, automation_id, {"tipo": "transferir_principal", "destino_id": copia_id})

        def exportou() -> dict[str, Any] | None:
            operacao = _operacao(adm, automation_id, interrompida["id"])
            passos = {p["chave"]: p["estado"] for p in operacao["passos"]}
            return operacao if passos.get("exportar") == "concluido" or operacao["estado"] not in ABERTAS else None

        no_corte = esperar(exportou, 180, lambda: _passos(_operacao(adm, automation_id, interrompida["id"])))
        copia.nucleo.matar()
        assert no_corte["estado"] in ABERTAS, _passos(no_corte)
        cancelada = adm.post(f"/api/v1/automations/{automation_id}/dados/operacoes/{interrompida['id']}/cancelar")
        assert cancelada.status_code == 200, cancelada.text
        # A origem é desbloqueada já; o descarte no destino espera ele voltar.
        esperar(lambda: _maquina_no_conjunto(_dados(adm, automation_id), principal_id)["bloqueio"] is None
                and _bloqueio_local(principal, chave) is None, 120,
                lambda: f"a origem não foi desbloqueada:\n{_passos(_operacao(adm, automation_id, interrompida['id']))}")
        copia.reiniciar()
        copia.nucleo.esperar("conectado", timeout=60)
        final = _esperar_fim(adm, automation_id, interrompida["id"], maquinas, 180)
        assert final["estado"] == "recuperada" and final["codigo"] == "CANCELADA", f"{final['estado']}\n{_passos(final)}"
        dados = _dados(adm, automation_id)
        assert dados["conjunto"]["principal"] == principal_id and dados["conjunto"]["identidade"] == oficial
        assert _maquina_no_conjunto(dados, principal_id)["papel"] == "principal"
        assert _maquina_no_conjunto(dados, principal_id)["bloqueio"] is None and _bloqueio_local(principal, chave) is None
        assert _maquina_no_conjunto(dados, copia_id)["papel"] == "copia"
        assert _sha256(banco_principal) == antes and _ler_banco(banco_principal)["identidade"] == oficial
        _sem_temporarios(maquinas, interrompida["id"])
        print("5. transferência interrompida (destino caiu, cancelada): recuperada; origem principal e desbloqueada;"
              f" temporários apagados nas duas pontas\n{_passos(final)}")

        # 6 e 7. Uma execução pedida e entregue pela fila à principal (ainda sem oferta) logo antes da transferência; com
        # a transferência aberta, pedir execução é recusado (422) e a oferta que sai depois do bloqueio é recusada pelo
        # núcleo de verdade com DADOS_BLOQUEADOS (recusa não é falha: o job volta para a fila).
        pedido = adm.post("/api/v1/fila/execucoes", json={"automation_version_id": version_id, "itens": [], "parametros": {},
                                                          "prioridade": 0})
        assert pedido.status_code == 201, pedido.text
        execucao = pedido.json().get("execution_id") or pedido.json()["id"]
        despachar_agora(sessao)
        sessao.expire_all()
        assert sessao.scalar(text("SELECT status FROM task_executions WHERE execution_id = :e"), {"e": execucao}) == "ready", \
            _decisoes(sessao, execucao)
        antes = _sha256(banco_principal)
        transferir = _iniciar(adm, automation_id, {"tipo": "transferir_principal", "destino_id": copia_id})
        recusado = adm.post("/api/v1/fila/execucoes", json={"automation_version_id": version_id, "itens": [],
                                                            "parametros": {}, "prioridade": 0})
        assert recusado.status_code == 422 and "transferir principal" in recusado.text, recusado.text

        def bloqueada() -> bool:
            passos = {p["chave"]: p["estado"] for p in _operacao(adm, automation_id, transferir["id"])["passos"]}
            return passos.get("bloquear") == "concluido"

        esperar(bloqueada, 120, lambda: _passos(_operacao(adm, automation_id, transferir["id"])))
        agent_da_origem = principal.nucleo.status()["agent_id"]

        def recusada() -> list[tuple[str | None, str]] | None:
            ofertar_agora(sessao)
            ofertas = _ofertas(sessao, execucao)
            return ofertas if any(codigo for codigo, _ in ofertas) else None

        ofertas = esperar(recusada, 120, lambda: f"a oferta não foi respondida: {_ofertas(sessao, execucao)}\n"
                                                 f"{_decisoes(sessao, execucao)}\n{principal.nucleo.final_do_log()}")
        assert ofertas[0] == ("DADOS_BLOQUEADOS", agent_da_origem), ofertas
        assert _aceita(sessao, execucao) is None, "uma execução foi aceita com a transferência em andamento"
        print(f"6. com a transferência aberta: pedir execução -> 422; a oferta à origem bloqueada foi recusada pelo núcleo"
              f" com {ofertas[0][0]}")

        final = _esperar_fim(adm, automation_id, transferir["id"], maquinas, 900)
        assert final["estado"] == "concluida", f"{final['estado']} {final['codigo']} {final['erro']}\n{_passos(final)}"
        dados = _dados(adm, automation_id)
        papeis = {m["id"]: (m["papel"], m["bloqueio"]) for m in dados["maquinas"]}
        assert papeis[copia_id] == ("principal", None), papeis
        assert papeis[principal_id] == ("antiga_principal", "transferido"), papeis
        assert dados["conjunto"]["principal"] == copia_id and dados["conjunto"]["identidade"] == oficial
        no_destino = _ler_banco(_banco(copia, chave))
        assert no_destino["identidade"] == oficial and no_destino["linhas"] == linhas, no_destino
        assert banco_principal.is_file() and _sha256(banco_principal) == antes, "o banco da antiga principal mudou ou sumiu"
        assert _ler_banco(banco_principal)["identidade"] == oficial
        assert (_bloqueio_local(principal, chave) or {}).get("motivo") == "transferido"
        validou = next(e["em"] for e in copia.nucleo.eventos_do_log() if e["evento"] == "dados.passo_concluido"
                       and e["dados"]["passo"] == f"{transferir['id']}.validar")
        protegeu = next(e["em"] for e in principal.nucleo.eventos_do_log() if e["evento"] == "dados.bloqueado"
                        and e["dados"].get("passo") == f"{transferir['id']}.proteger_origem")
        testes = [e["em"] for e in copia.nucleo.eventos_do_log() if e["evento"] == "implantacao.testes" and validou < e["em"] < protegeu]
        assert testes, f"o destino não rodou os testes de prontidão entre o validar ({validou}) e a troca ({protegeu})"
        _sem_temporarios(maquinas, transferir["id"])
        print(f"7. principal transferida para {copia.nome} ({time.monotonic() - inicio:.0f}s): identidade oficial no SQLite"
              f" dela; {principal.nome} antiga_principal/transferido com o banco intacto\n{_passos(final)}")

        # A execução que esperava roda na nova principal, sobre os dados oficiais. A Fila tira da vez a antiga principal
        # (e a cópia): a automação com dados executa só na principal. A antiga continua no ar e não recebe oferta; a nova
        # pode recusar enquanto aplica o estado desejado novo (IMPLANTACAO_PENDENTE), e o job volta para ela.
        ofertas_antes = len(_ofertas(sessao, execucao))
        def rodando() -> tuple[str, str] | None:
            despachar_agora(sessao)
            ofertar_agora(sessao)
            return _aceita(sessao, execucao)

        tentativa, agent = esperar(rodando, 240, lambda: f"a execução não foi aceita: {_ofertas(sessao, execucao)}\n"
                                                         f"{copia.nucleo.final_do_log()}")
        assert agent == copia.nucleo.status()["agent_id"], "a execução foi para quem não é a principal"
        depois = _ofertas(sessao, execucao)[ofertas_antes:]
        assert all(quem != agent_da_origem for _, quem in depois), f"a antiga principal recebeu oferta: {depois}"
        esperar(lambda: _estado_da_tentativa(sessao, tentativa) in ("succeeded", "failed", "cancelled"), 300,
                lambda: f"a execução não terminou: {_estado_da_tentativa(sessao, tentativa)}\n{copia.nucleo.final_do_log()}")
        assert _estado_da_tentativa(sessao, tentativa) == "succeeded", copia.nucleo.final_do_log()
        assert f"linhas=3 identidade={oficial} conjunto={oficial}" in " ".join(_logs(sessao, tentativa)), _logs(sessao, tentativa)
        execucao = None
        print(f"   a execução pedida antes rodou na nova principal: {_logs(sessao, tentativa)}")

        # 8. Nenhum conteúdo dos dados no Portal; o token da transferência some no fim.
        sessao.expire_all()
        binarias = sessao.execute(text(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_name = ANY(:t)"
            " AND data_type IN ('bytea', 'oid')"), {"t": list(TABELAS_DOS_DADOS)}).all()
        assert binarias == []
        conjunto_id = dados["conjunto"]["id"]
        for tabela, filtro in (("conjuntos_de_dados", "id"), ("maquinas_do_conjunto", "conjunto_id"),
                               ("operacoes_de_dados", "conjunto_id"), ("backups_de_dados", "conjunto_id")):
            texto = json.dumps([dict(r) for r in sessao.execute(
                text(f"SELECT * FROM {tabela} WHERE {filtro} = :c"), {"c": conjunto_id}).mappings()], default=str)
            assert marca_das_linhas not in texto and "SQLite format 3" not in texto, tabela
        comandos = json.dumps([p for (p,) in sessao.execute(text(
            "SELECT payload FROM agent_commands WHERE message_type = 'agent.dados.pedido' AND payload->>'chave' = :k"),
            {"k": chave})])
        assert marca_das_linhas not in comandos
        tokens = sessao.execute(text("SELECT id, token, token_valido_ate FROM operacoes_de_dados WHERE conjunto_id = :c"),
                                {"c": conjunto_id}).all()
        assert len(tokens) == 5 and all(t is None and v is None for _, t, v in tokens), tokens
        for maquina in maquinas:
            maquina.nucleo.conferir_contrato()
        print(f"8. Portal sem conteúdo dos dados e sem token; {len(tokens)} operações. Total {time.monotonic() - inicio:.0f}s")
    finally:
        if execucao is not None:
            sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE execution_id = :e"
                                " AND status IN ('queued', 'ready')"), {"e": execucao})
            sessao.commit()
        if adm is not None:
            adm.close()
        for maquina in maquinas:
            maquina.fechar()


def _executar_e_ler(adm, sessao, version_id: int, maquina: Maquina) -> str:
    """Pede a execução, espera o núcleo de verdade aceitar e terminar, e devolve o log da tentativa."""
    from modules.dispatch.api.fila import despachar_agora

    pedido = adm.post("/api/v1/fila/execucoes", json={"automation_version_id": version_id, "itens": [], "parametros": {},
                                                      "prioridade": 0})
    assert pedido.status_code == 201, pedido.text
    execucao = pedido.json().get("execution_id") or pedido.json()["id"]
    try:
        def aceita() -> tuple[str, str] | None:
            despachar_agora(sessao)
            ofertar_agora(sessao)
            return _aceita(sessao, execucao)

        tentativa, _ = esperar(aceita, 600, lambda: f"{_ofertas(sessao, execucao)}\n{_decisoes(sessao, execucao)}\n"
                                                  f"{maquina.nucleo.final_do_log()}")
        esperar(lambda: _estado_da_tentativa(sessao, tentativa) in ("succeeded", "failed", "cancelled"), 300,
                lambda: maquina.nucleo.final_do_log())
        assert _estado_da_tentativa(sessao, tentativa) == "succeeded", maquina.nucleo.final_do_log()
        return " ".join(_logs(sessao, tentativa))
    except BaseException:
        sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE execution_id = :e"
                            " AND status IN ('queued', 'ready')"), {"e": execucao})
        sessao.commit()
        raise


def test_assistente_env_dump_execucao_e_atualizacao_com_agent_de_verdade(
        sessao, portal_real, gestor, nucleo_exe, sessao_exe, raiz_de_teste, wheels_com_yaml, python_assinado, tmp_path) -> None:
    """O assistente de publicação de ponta a ponta (12/12/2026; ADR-073), com o núcleo de verdade e SQLite de verdade:

    1. ``.env`` importado antes de a versão ir à máquina: prévia sem valores; aplicar põe a declarada e duas novas
       (uma sensível) no cofre.
    2. Dados: a máquina e um dump que está nela (um SQLite com linhas, sem a marca do Portal).
    3. Distribuída: quando a versão fica instalada, o Portal inicia a importação sozinho; o Agent restaura, grava a
       identidade oficial e valida; o dump de origem não muda.
    4. Executa: o processo recebeu as três variáveis (a sensível sem aparecer no log) e leu as linhas importadas.
    5. Valor trocado sem publicar de novo: a execução seguinte usa o valor novo.
    6. Versão nova com uma variável nova: só ela aparece como novidade, os valores continuam, os dados continuam na
       principal com a mesma identidade e nada é importado de novo.
    """
    analise = {"formato": "biason-requisitos/1", "divergencias": [], "segredos": [], "variaveis": [
        {"nome": "AMBIENTE", "sensivel": False, "obrigatorio": True, "declarada": True, "fornecida_por": None,
         "na_execucao": True, "origens": []}]}
    automation_id, version_id, chave = _versao_com_dados(sessao, wheels_com_yaml, python_assinado, requisitos=analise)
    dump = tmp_path / "dumps" / "folha.db"
    dump.parent.mkdir()
    linhas = [("201", "Empresa X"), ("202", "Empresa Y")]
    _gravar_linhas(dump, linhas)
    sha_do_dump = _sha256(dump)
    adm = None
    try:
        maquina = Maquina(nucleo_exe, sessao_exe, portal_real, gestor, tmp_path / "m1", raiz_de_teste,
                          "--porta-de-transferencia", "0")
        adm = _administrador(portal_real, sessao)
        machine_id = _machine_id(sessao, maquina)
        base = f"/api/v1/automations/{automation_id}"

        # 1. O .env, antes de a versão ir à máquina.
        env = "AMBIENTE=producao\nPASTA_SAIDA=C:\\saida\nAPI_TOKEN=tk-123\n"
        previa = adm.post(f"{base}/requisitos/env", json={"texto": env})
        assert previa.status_code == 200, previa.text
        assert "tk-123" not in previa.text and "producao" not in previa.text
        assert {i["nome"]: i["situacao"] for i in previa.json()["itens"]} == {
            "AMBIENTE": "preenche", "PASTA_SAIDA": "nova", "API_TOKEN": "nova"}
        aplicado = adm.post(f"{base}/requisitos/env", json={"texto": env, "aplicar": True})
        assert aplicado.status_code == 200 and aplicado.json()["aplicadas"] == 3, aplicado.text
        assert aplicado.json()["requisitos"]["pronto"] is True
        sensivel = {v["nome"]: v["sensivel"] for v in aplicado.json()["requisitos"]["plano"]["variaveis"]}
        assert sensivel == {"AMBIENTE": False, "PASTA_SAIDA": False, "API_TOKEN": True}

        # 2. Os dados: esta máquina, importando o dump que está nela.
        escolha = adm.put(f"{base}/dados/preparacao", json={"maquina_id": machine_id, "tipo": "importar", "caminho": str(dump)})
        assert escolha.status_code == 200, escolha.text
        print(f"\n1-2. .env aplicado (3 valores no cofre) e dump escolhido: {dump}")

        # 3. Distribuída: a importação começa sozinha quando a versão fica instalada.
        _distribuir(sessao, version_id, [maquina], python_assinado)

        def importou() -> dict[str, Any] | None:
            operacao = next((o for o in _dados(adm, automation_id)["operacoes"] if o["tipo"] == "importar"), None)
            return operacao if operacao and operacao["estado"] not in ABERTAS else None

        operacao = esperar(importou, 900, lambda: f"{maquina.nucleo.final_do_log()}\n{_diagnostico(sessao, maquina)}")
        assert operacao["estado"] == "concluida" and operacao["automatica"] is True, _passos(operacao)
        dados = _dados(adm, automation_id)
        oficial = dados["conjunto"]["identidade"]
        assert dados["preparacao"] is None and dados["conjunto"]["principal"] == machine_id
        lido = _ler_banco(_banco(maquina, chave))
        assert lido["linhas"] == linhas and lido["identidade"] == oficial, lido
        assert _sha256(dump) == sha_do_dump, "a importação mexeu no dump de origem"
        print(f"3. importação automática concluída:\n{_passos(operacao)}")

        # 4. Executa com as variáveis e os dados importados.
        log = _executar_e_ler(adm, sessao, version_id, maquina)
        assert f"linhas=2 identidade={oficial}" in log and "ambiente=producao" in log, log
        assert "saida=C:\\saida" in log and "token_ok=True" in log and "tk-123" not in log, log
        print(f"4. executou: {log}")

        # 5. Valor trocado sem publicar de novo.
        trocado = adm.put(f"{base}/requisitos", json={"valores": {f"ambiente.{chave}": {"ambiente": "teste"}}})
        assert trocado.status_code == 200, trocado.text
        log = _executar_e_ler(adm, sessao, version_id, maquina)
        assert "ambiente=teste" in log, log
        print(f"5. valor trocado sem republicar: {log}")

        # 6. Versão nova: só a novidade; valores, dados e identidade continuam; nada é importado de novo.
        analise_nova = json.loads(json.dumps(analise))
        analise_nova["variaveis"].append({"nome": "LIMITE_DE_EMPRESAS", "sensivel": False, "obrigatorio": False,
                                          "fornecida_por": None, "na_execucao": True, "origens": []})
        _, versao_nova, _ = _versao_com_dados(sessao, wheels_com_yaml, python_assinado, chave=chave,
                                              automation_id=automation_id, versao="1.1.0", requisitos=analise_nova)
        requisitos = adm.get(f"{base}/requisitos").json()
        assert requisitos["novidades"] == [{"nome": "LIMITE_DE_EMPRESAS", "motivo": "nova"}]
        assert requisitos["pronto"] is True
        _distribuir(sessao, versao_nova, [maquina], python_assinado)
        log = _executar_e_ler(adm, sessao, versao_nova, maquina)
        assert f"linhas=2 identidade={oficial}" in log and "ambiente=teste" in log, log
        dados = _dados(adm, automation_id)
        assert [o["tipo"] for o in dados["operacoes"]].count("importar") == 1
        assert dados["conjunto"]["identidade"] == oficial and _ler_banco(_banco(maquina, chave))["linhas"] == linhas
        de_novo = adm.put(f"{base}/dados/preparacao", json={"maquina_id": machine_id, "tipo": "inicializar"})
        assert de_novo.status_code == 409, de_novo.text
        print(f"6. v1.1.0: novidade só LIMITE_DE_EMPRESAS; dados e valores preservados: {log}")
    finally:
        if adm is not None:
            adm.close()
