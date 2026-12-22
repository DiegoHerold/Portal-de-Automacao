"""Modo direto de ponta a ponta, como a Integração Contábil vai rodar na máquina .194.

Portal real (uvicorn) em HTTPS com uma CA de teste, no banco de teste. O SDK se inscreve,
espera a aprovação, abre a sessão por desafio assinado, recebe o job, manda eventos e a
imagem do passo, e encerra. Nada de servidor simulado: é o mesmo código que vai rodar.
"""

from __future__ import annotations

import io
import os
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from modules.dispatch.api.fila import despachar_agora
from tests.db.conftest import NOME
from tests.db.semente import automacao, publicar

BACKEND = Path(__file__).resolve().parents[2]
SDK = BACKEND.parent / "sdk" / "python"
if str(SDK) not in sys.path:
    sys.path.insert(0, str(SDK))

from portal_automacoes import Automacao  # noqa: E402
from portal_automacoes.instancia import Instancia, contexto_tls  # noqa: E402
from simuladores import certificados  # noqa: E402


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def portal_https(engine, tmp_path_factory):
    pasta = tmp_path_factory.mktemp("tls")
    ca, cert, chave = certificados.gerar(pasta, "localhost")
    porta = _porta_livre()
    ambiente = {**os.environ, "POSTGRES_DB": NOME, "LOCAL_STORAGE_PATH": str(pasta / "storage"),
                "STORAGE_BACKEND": "local", "PYTHONIOENCODING": "utf-8"}
    # O log vai para um arquivo: num pipe que ninguém lê, o buffer enche e o Portal de teste trava no meio do módulo.
    registro = open(pasta / "portal.log", "wb")  # noqa: SIM115 - fechado no fim da fixture
    processo = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(porta),
         "--ssl-certfile", str(cert), "--ssl-keyfile", str(chave)],
        cwd=BACKEND, env=ambiente, stdout=registro, stderr=subprocess.STDOUT)
    url = f"https://localhost:{porta}"
    tls = contexto_tls(str(ca))
    for _ in range(120):
        try:
            with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2, context=tls):
                break
        except OSError:
            if processo.poll() is not None:
                registro.close()
                pytest.fail((pasta / "portal.log").read_bytes().decode(errors="replace")[-3000:])
            time.sleep(0.5)
    else:
        processo.kill()
        pytest.fail("o Portal não subiu em HTTPS")
    yield SimpleNamespace(url=url, ca=str(ca), pasta=pasta)
    processo.terminate()
    processo.wait(timeout=20)
    registro.close()


def _jpeg() -> bytes:
    from PIL import Image, ImageDraw

    imagem = Image.new("RGB", (800, 450), (230, 236, 244))
    ImageDraw.Draw(imagem).rectangle([40, 40, 760, 410], outline=(20, 40, 70), width=4)
    saida = io.BytesIO()
    imagem.save(saida, "JPEG", quality=80)
    return saida.getvalue()


def test_integracao_pelo_modo_direto_de_ponta_a_ponta(portal_https, cliente, sessao, tmp_path) -> None:
    from modules.access.api.dependencies import get_current_user

    cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role=SimpleNamespace(slug="admin"), category_permissions=[], permissions=[])
    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    codigo = cliente.post(f"/api/v1/automations/{automation_id}/instancias-diretas/codigos").json()["codigo"]

    # Na máquina: inscrição por HTTPS validado pela CA; a chave privada fica no DPAPI.
    instancia = Instancia.inscrever(portal_https.url, codigo=codigo, nome="integracao-contabil",
                                    arquivo_ca=portal_https.ca, nome_maquina="MAQ194", pasta=tmp_path)
    assert instancia.status()["status"] == "pendente"
    credencial = (tmp_path / "integracao-contabil.json").read_text(encoding="utf-8")
    assert "BEGIN" not in credencial and "PRIVATE" not in credencial  # só o blob do DPAPI

    # No Portal: máquina cadastrada e instância aprovada nela.
    mch = cliente.post("/api/v1/maquinas", json={"nome": f"MAQ194-{uuid.uuid4().hex[:4]}"}).json()["id"]
    cliente.post(f"/api/v1/instancias-diretas/{instancia.id}/aprovar", json={"maquina_id": mch})
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa' AND id <> :m"), {"m": mch})
    sessao.commit()

    recarregada = Instancia.carregar(tmp_path / "integracao-contabil.json")  # como depois de reiniciar a máquina
    assert recarregada.status() == {"instancia_id": instancia.id, "status": "aprovada", "maquina_id": mch, "recebe_jobs": True}

    pedido = cliente.post("/api/v1/fila/execucoes", json={
        "automation_version_id": version_id, "itens": [{"chave": "5066", "rotulo": "Empresa 5066"}],
        "parametros": {"competencia": "10/2026", "modo": "completo"}})
    job_id = pedido.json()["jobs"][0]["job_id"]
    assert [e["job_id"] for e in despachar_agora(sessao)["entregues"]] == [job_id]

    job = recarregada.proximo_job(espera=5)
    assert job is not None and job.job_id == job_id and job.parametros["competencia"] == "10/2026"

    ambiente = {**recarregada.ambiente_do_job(job), "PORTAL_FILA_DIR": str(tmp_path / "fila")}
    with Automacao.conectar(versao_automacao="2.0.0", ambiente=ambiente) as automacao_sdk:
        with automacao_sdk.item("5066", rotulo="Empresa 5066"):
            with automacao_sdk.etapa("trocar_empresa"):
                automacao_sdk.passo("Trocou para a empresa 5066", imagem=_jpeg())
                automacao_sdk.log("Empresa 5066 ativa na barra de status")
        automacao_sdk.resumo("1 empresa integrada")

    # O Portal viu tudo: imagem pronta, job concluído e a máquina livre de novo.
    sessao.expire_all()
    visao = cliente.get(f"/api/v1/execucoes/{job.execucao_id}/acompanhar").json()
    assert visao["agora"]["tela"]["imagem"] == {"situacao": "pronta", "motivo": None}
    assert visao["jobs"][0]["status"] == "succeeded" and visao["jobs"][0]["maquina_nome"].startswith("MAQ194")
    logs = cliente.get(f"/api/v1/execucoes/{job.execucao_id}/logs").json()["logs"]
    assert "Empresa 5066 ativa na barra de status" in [l["texto"] for l in logs]
    travas = sessao.execute(text("SELECT count(*) FROM resource_locks WHERE machine_id = :m AND status = 'active'"),
                            {"m": mch}).scalar_one()
    assert travas == 0
    print(f"\nponta a ponta (HTTPS + CA validada): inscrição -> aprovação em {mch} -> job {job_id} -> eventos e "
          f"imagem -> {visao['jobs'][0]['status']}; tela {visao['agora']['tela']['imagem_id']} pronta; máquina livre")


def test_tres_janelas_numa_execucao_so_ficam_separadas_no_portal(portal_https, cliente, sessao, tmp_path) -> None:
    """ADR-083: o SDK trata três empresas ao mesmo tempo; o Portal guarda cada print com a sua empresa e mostra uma
    tela por janela. Uma delas para num CAPTCHA: só ela aparece esperando, e só o tempo dela é descontado."""
    import threading

    from modules.access.api.dependencies import get_current_user

    cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role=SimpleNamespace(slug="admin"), category_permissions=[], permissions=[])
    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    sessao.execute(text("UPDATE automation_versions SET manifest = jsonb_set(manifest, '{items,together}', 'true') "
                        "WHERE id = :v"), {"v": version_id})  # itens: {juntos: true} no automation.yaml
    sessao.execute(text("UPDATE automation_manifests SET normalized_content = jsonb_set(normalized_content, "
                        "'{items,together}', 'true') WHERE automation_version_id = :v"), {"v": version_id})
    sessao.commit()
    codigo = cliente.post(f"/api/v1/automations/{automation_id}/instancias-diretas/codigos").json()["codigo"]
    instancia = Instancia.inscrever(portal_https.url, codigo=codigo, nome="det", arquivo_ca=portal_https.ca,
                                    nome_maquina="MAQ-DET", pasta=tmp_path)
    mch = cliente.post("/api/v1/maquinas", json={"nome": f"DET-{uuid.uuid4().hex[:4]}"}).json()["id"]
    cliente.post(f"/api/v1/instancias-diretas/{instancia.id}/aprovar", json={"maquina_id": mch})
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa' AND id <> :m"), {"m": mch})
    sessao.commit()
    assert instancia.status()["recebe_jobs"]
    chaves = ["10", "20", "30", "40", "50", "60"]
    pedido = cliente.post("/api/v1/fila/execucoes", json={
        "automation_version_id": version_id, "itens": [{"chave": c, "rotulo": f"Empresa {c}"} for c in chaves]})
    assert len(pedido.json()["jobs"]) == 1, "várias janelas, mas uma execução e um job"
    assert [e["job_id"] for e in despachar_agora(sessao)["entregues"]] == [pedido.json()["jobs"][0]["job_id"]]
    job = instancia.proximo_job(espera=5)
    assert job is not None

    juntas, soltar, parada = threading.Barrier(4, timeout=30), threading.Event(), threading.Event()
    ambiente = {**instancia.ambiente_do_job(job), "PORTAL_FILA_DIR": str(tmp_path / "fila"), "PORTAL_ENVIO_EM_SEGUNDO_PLANO": "1"}
    terminou: list = []

    def rodar() -> None:
        with Automacao.conectar(versao_automacao="1.0.0", ambiente=ambiente) as a:
            def processar(item) -> None:
                with a.etapa("trocar_empresa"):
                    a.passo(f"Tela da empresa {item.chave}", imagem=_jpeg())
                    a.log(f"Empresa {item.chave} aberta")
                    if item.chave in ("10", "20", "30"):
                        juntas.wait()
                        if item.chave == "20":
                            with a.pausa("espera_externa", detalhe="CAPTCHA no gov.br"):
                                parada.set()
                                soltar.wait(30)
                        else:
                            soltar.wait(30)
            terminou.append(a.rodar_lote(processar, job.itens, janelas=3))

    linha = threading.Thread(target=rodar, daemon=True)
    linha.start()
    juntas.wait()  # as três janelas com empresa aberta e print enviado
    assert parada.wait(10)
    for _ in range(40):  # o envio é em segundo plano
        sessao.expire_all()
        visao = cliente.get(f"/api/v1/execucoes/{job.execucao_id}/acompanhar").json()
        if len(visao["agora"]["janelas"]) == 3 and any(j["pausa"] for j in visao["agora"]["janelas"]):
            break
        time.sleep(0.25)
    time.sleep(1.2)  # a pausa da janela 2 dura mais que o resto do trabalho
    painel = cliente.get("/api/v1/painel").json()
    soltar.set()
    linha.join(60)
    assert terminou and sorted(terminou[0].ok) == chaves

    janelas = {j["item"]: j for j in visao["agora"]["janelas"]}
    assert set(janelas) == {"10", "20", "30"}
    for c, j in janelas.items():
        assert j["rotulo"] == f"Empresa {c}" and j["tela"]["rotulo"] == f"Tela da empresa {c}" and j["tela"]["item"] == c
        assert j["tela"]["imagem"] == {"situacao": "pronta", "motivo": None}
    assert len({j["tela"]["imagem_id"] for j in janelas.values()}) == 3
    assert [c for c, j in janelas.items() if j["pausa"]] == ["20"] and visao["agora"]["pausa"] is None
    assert visao["situacao"]["tipo"] == "janela_esperando"
    cartao = next(e for e in painel["execucoes"] if e["execucao_id"] == job.execucao_id)
    assert len(cartao["janelas"]) == 3 and all(j["tela"]["imagem"]["situacao"] == "pronta" for j in cartao["janelas"])

    # Salvo: um print por empresa, cada passo e cada log com a empresa certa, um resultado só.
    sessao.expire_all()
    fim = cliente.get(f"/api/v1/execucoes/{job.execucao_id}/acompanhar").json()
    assert fim["jobs"][0]["status"] == "succeeded" and fim["agora"]["progresso"]["atual"] == 6
    assert {p["item"]: p["rotulo"] for p in fim["agora"]["passos"]} == {c: f"Tela da empresa {c}" for c in chaves}
    assert sessao.execute(text("SELECT count(*) FROM step_images WHERE execution_id = :e AND status = 'pronta'"),
                          {"e": job.execucao_id}).scalar_one() == 6
    logs = cliente.get(f"/api/v1/execucoes/{job.execucao_id}/logs").json()["logs"]
    assert {l["item"]: l["texto"] for l in logs if l["item"]} == {c: f"Empresa {c} aberta" for c in chaves}
    descontado = dict(sessao.execute(text("SELECT item_key, paused_seconds FROM step_runs WHERE execution_id = :e"),
                                     {"e": job.execucao_id}).all())
    assert descontado["20"] >= 1 and descontado["10"] == 0 and descontado["30"] == 0


def test_captcha_vira_pendencia_e_aviso_na_hora_e_o_prazo_para_a_execucao(portal_https, cliente, sessao, tmp_path,
                                                                          monkeypatch) -> None:
    """ADR-094: a automação pede uma pessoa (CAPTCHA). A espera aparece em Pendências com o print e o prazo, o aviso
    vai para quem pediu, e, se ela seguir parada depois do prazo, o Portal para a execução com o motivo."""
    import threading
    from datetime import UTC, datetime, timedelta

    from modules.access.api.dependencies import get_current_user
    from modules.dispatch.infrastructure.adapters.esperas import parar_esperas_vencidas
    from modules.telemetry.infrastructure.adapters.notificacoes import anexos_da_ocorrencia, build_detectar
    from portal_automacoes import ParadaSolicitada

    cliente.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=1, role=SimpleNamespace(slug="admin"), category_permissions=[], permissions=[])
    automation_id, version_id = automacao(sessao)
    publicar(sessao, version_id)
    codigo = cliente.post(f"/api/v1/automations/{automation_id}/instancias-diretas/codigos").json()["codigo"]
    instancia = Instancia.inscrever(portal_https.url, codigo=codigo, nome="det", arquivo_ca=portal_https.ca,
                                    nome_maquina="MAQ-CAPTCHA", pasta=tmp_path)
    mch = cliente.post("/api/v1/maquinas", json={"nome": f"CAP-{uuid.uuid4().hex[:4]}"}).json()["id"]
    cliente.post(f"/api/v1/instancias-diretas/{instancia.id}/aprovar", json={"maquina_id": mch})
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa' AND id <> :m"), {"m": mch})
    sessao.commit()
    assert instancia.status()["recebe_jobs"]  # o primeiro sinal da máquina
    pedido = cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": version_id,
                                                          "itens": [{"chave": "77", "rotulo": "Empresa 77"}]})
    assert len(pedido.json()["jobs"]) == 1, pedido.json()
    entregues = despachar_agora(sessao)
    assert [e["job_id"] for e in entregues["entregues"]] == [pedido.json()["jobs"][0]["job_id"]]
    job = instancia.proximo_job(espera=5)
    assert job is not None
    execucao = job.execucao_id
    sessao.execute(text("UPDATE orchestration_executions SET requested_by = '1' WHERE id = :e"), {"e": execucao})
    sessao.commit()

    esperando, saida = threading.Event(), []
    ambiente = {**instancia.ambiente_do_job(job), "PORTAL_FILA_DIR": str(tmp_path / "fila"), "PORTAL_ENVIO_EM_SEGUNDO_PLANO": "1"}

    def rodar() -> None:
        try:
            with Automacao.conectar(versao_automacao="1.0.0", ambiente=ambiente) as a, a.item("77", "Empresa 77"):
                with a.aguardar_pessoa("CAPTCHA no gov.br", orientacao="Resolva o desafio no Chrome.",
                                       imagem=_jpeg()) as espera:
                    esperando.set()
                    while True:
                        espera.conferir()
                        a.dormir(0.2)
        except ParadaSolicitada as exc:
            saida.append(exc)

    linha = threading.Thread(target=rodar, daemon=True)
    linha.start()
    assert esperando.wait(20)
    agora = None
    for _ in range(60):  # o envio é em segundo plano
        sessao.expire_all()
        corpo = cliente.get("/api/v1/pendencias/agora").json()
        agora = next((e for e in corpo["agora"] if e["execucao_id"] == execucao), None)
        if agora and agora["imagem_id"]:
            break
        time.sleep(0.25)
    assert agora is not None and agora["motivo"] == "CAPTCHA no gov.br" and agora["prazo_s"] == 600
    assert agora["orientacao"] == "Resolva o desafio no Chrome." and agora["item"] == "77" and agora["imagem_id"]
    assert agora["maquina"] and agora["pode_parar"] is True
    assert cliente.get("/api/v1/pendencias/contagem").json()["total"] >= 1
    visao = cliente.get(f"/api/v1/execucoes/{execucao}/acompanhar").json()
    assert visao["agora"]["pausa"]["motivo"] == "pessoa" and visao["agora"]["pausa"]["prazo_s"] == 600

    # O aviso: quem pediu recebe mesmo sem ter ligado o tipo, e o e-mail leva o print.
    build_detectar(sessao).execute()
    chave = f"pessoa:{agora['id']}"
    ocorrencia = sessao.execute(text("SELECT id, chave, titulo, link FROM notifications WHERE chave = :c"),
                                {"c": chave}).one()
    assert ocorrencia.link == "/pendencias" and ocorrencia.titulo.endswith("precisa de você agora")
    assert sessao.execute(text("SELECT count(*) FROM notification_deliveries WHERE notification_id = :n AND user_id = 1"),
                          {"n": ocorrencia.id}).scalar_one() == 1
    from infrastructure.storage.factory import get_package_storage

    monkeypatch.setattr(get_package_storage(), "root", portal_https.pasta / "storage")  # a pasta do Portal de teste
    anexos = anexos_da_ocorrencia(sessao, ocorrencia)
    assert len(anexos) == 1 and anexos[0][1].startswith("image/") and anexos[0][2]

    # Dentro do prazo nada para; depois do prazo e da folga, o Portal para a execução com o motivo.
    assert parar_esperas_vencidas(sessao, datetime.now(UTC) + timedelta(minutes=5)) == []
    assert parar_esperas_vencidas(sessao, datetime.now(UTC) + timedelta(minutes=11, seconds=5)) == [execucao]
    linha.join(30)
    assert saida, "a automação recebeu a parada"
    sessao.expire_all()
    for _ in range(40):
        fim = cliente.get(f"/api/v1/execucoes/{execucao}/acompanhar").json()
        if fim["jobs"][0]["status"] in ("cancelled", "failed"):
            break
        time.sleep(0.25)
    assert fim["jobs"][0]["status"] == "cancelled"
    assert "Ninguém resolveu em 10 min: CAPTCHA no gov.br" in (fim["jobs"][0].get("failure_summary") or str(fim))
    assert not [e for e in cliente.get("/api/v1/pendencias/agora").json()["agora"] if e["execucao_id"] == execucao]
