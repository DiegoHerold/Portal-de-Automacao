"""Fase 5 do Agent novo (etapa 1): o Portal Biason executa uma automação de verdade, de ponta a ponta.

O núcleo .NET e o host de sessão (``agent/src``) contra um Portal de verdade (``tests/db/portal_real.py``), na conta de
quem roda os testes (no lugar do robô: o host de sessão é o mesmo programa, só a conta muda). A automação é um script
PowerShell num pacote assinado pela cadeia de teste, com a ``entrada`` no manifesto assinado.

1. Pedido pela Fila → oferta → aceite → commit → entrada por HTTPS → pacote conferido → host de sessão lança num Job
   Object → cada linha da saída vira um ``log`` → arquivo da pasta de artefatos vai ao Portal → fim ``ok``; o job e a
   execução fecham, e a pasta de trabalho da tentativa some.
2. Cancelar agora: a árvore inteira cai (o neto também) e a execução fecha como cancelada.
3. Python (etapa 2): o pacote assinado leva ``.python-version``, ``requirements.txt`` com hashes e as wheels (o SDK e o
   que ele usa). O Agent baixa o runtime assinado (o Python deste PC, assinado pela cadeia de teste com
   ``tools/publicacao assinar-runtime``), monta o venv da versão só com as wheels do pacote e roda ``python -I -B``; os
   eventos vêm pelo SDK, no modo agente.

4. Eco (etapa 3), a automação de certificação (``agent/eco``), montada pelo ``montar.py`` dela: segredo pedido pelo
   pipe e entregue pelo Portal na rota da tentativa (o valor chega ao Portal só como ``***``, nem no log do Agent),
   e-mail pelo Portal, prints pelo pipe guardados cifrados até o envio, arquivo entregue; e "parar depois do item".

As wheels do SDK saem de ``pip wheel sdk/python[imagens]`` (precisa do PyPI ou do cache do pip; sem os dois, os testes do
Python são pulados e dizem o motivo).

Rodar só este arquivo (em ``backend/``)::

    .venv\\Scripts\\python.exe -m pytest -q -p no:cacheprovider -W ignore tests/db/test_agent_execucao_dotnet.py -s
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from tests.db.portal_real import ip_de_maquina
from tests.db.semente import automacao, ofertar_agora, publicar
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_dotnet import Nucleo, _aprovar, _nome, esperar, gestor, nucleo_exe  # noqa: F401 - fixtures

pytestmark = pytest.mark.skipif(sys.platform != "win32" or shutil.which("dotnet") is None,
                                reason="o Agent .NET é só para Windows e precisa do SDK do .NET")

REPOSITORIO = Path(__file__).resolve().parents[3]
SESSAO = REPOSITORIO / "agent" / "src" / "Biason.Agent.Session" / "Biason.Agent.Session.csproj"

RODAR_OK = """$job = Get-Content -Raw -Path $env:PORTAL_JOB_ARQUIVO | ConvertFrom-Json
Write-Output "ola do powershell: competencia $($job.parametros.competencia), $($job.itens.Count) item(ns)"
[Console]::Error.WriteLine("linha no stderr")
Set-Content -Path (Join-Path $env:AUTOMATION_ARTIFACTS_PATH 'resultado.txt') -Value 'feito pelo powershell'
exit 0
"""

RODAR_LONGO = """$neto = Start-Process -FilePath ping.exe -ArgumentList '-n','600','127.0.0.1' -NoNewWindow -PassThru
Write-Output "neto $($neto.Id)"
Start-Sleep -Seconds 600
"""


@pytest.fixture(scope="session")
def sessao_exe(tmp_path_factory) -> Path:
    """Compila o host de sessão uma vez, numa pasta temporária."""
    saida = tmp_path_factory.mktemp("sessao_dotnet")
    resultado = subprocess.run(["dotnet", "build", str(SESSAO), "-c", "Debug", "-warnaserror", "-nologo", "-o", str(saida)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert resultado.returncode == 0, resultado.stdout[-4000:] + resultado.stderr[-2000:]
    exe = saida / "PortalBiason.Sessao.exe"
    assert exe.is_file()
    return exe


@pytest.fixture(autouse=True)
def _so_as_maquinas_do_cenario(sessao):
    """Cada cenário começa sem as máquinas e os jobs esperando de testes anteriores (o banco é da sessão)."""
    sessao.execute(text("UPDATE machines SET status = 'inativa' WHERE status = 'ativa'"))
    sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE status IN ('queued', 'ready')"))
    sessao.commit()


def _meu_sid() -> str:
    saida = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True).stdout
    return saida.strip().split(",")[-1].strip('"')


class Maquina:
    """Núcleo e host de sessão rodando, aprovados e prontos para executar."""

    def __init__(self, nucleo_exe: Path, sessao_exe: Path, portal: Any, gestor: Any, pasta: Path, raiz: Path,
                 *extras: str) -> None:
        self.sid = _meu_sid()
        self.pipe = f"PortalBiason.Sessao.Teste.{os.urandom(4).hex()}"
        self.pipe_da_janela = f"PortalBiason.Janela.Teste.{os.urandom(4).hex()}"
        self.nome = _nome()
        # Pasta curta, como a de produção (ProgramData\Portal Biason): o Playwright tem caminhos longos dentro do venv,
        # e sob a pasta do pytest passaria do limite de 260 do Windows.
        import tempfile

        self.dados = Path(tempfile.mkdtemp(prefix="pb"))
        # Guardado para subir o núcleo de novo com a mesma identidade (``reiniciar``).
        self._nucleo = (nucleo_exe, portal, self.dados, self.nome, ip_de_maquina(), "--identidade", "software",
                        "--raiz", str(raiz), "--contas-que-executam", self.sid, "--pipe-da-sessao", self.pipe,
                        "--pipe-da-janela", self.pipe_da_janela, *extras)
        self.nucleo = Nucleo(*self._nucleo)
        status = self.nucleo.esperar("pendente")
        _aprovar(gestor, self.nucleo, status)
        self.nucleo.esperar("conectado")
        self.logs_do_host = pasta / "host-logs"
        self.host = subprocess.Popen([str(sessao_exe), "--pipe", self.pipe, "--servidor-esperado", self.sid,
                                      "--pasta-permitida", str(self.dados / "automacoes"),
                                      "--pasta-permitida", str(self.dados / "ambientes"),
                                      "--pasta-permitida", os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
                                      "--logs", str(self.logs_do_host)],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def reiniciar(self) -> None:
        """Sobe o núcleo de novo na mesma pasta (mesma identidade, outra instância), com o host de sessão que já roda."""
        self.nucleo = Nucleo(*self._nucleo)

    def fechar(self) -> None:
        if self.host.poll() is None:
            self.host.kill()
            self.host.wait(timeout=10)
        self.nucleo.parar()
        def gravavel(funcao: Any, caminho: str, _erro: BaseException) -> None:  # os pacotes são extraídos somente leitura
            os.chmod(caminho, 0o666)
            funcao(caminho)

        shutil.rmtree(self.dados, onexc=gravavel)


@pytest.fixture
def maquina(nucleo_exe, sessao_exe, portal_real, gestor, tmp_path, raiz_de_teste):
    m = Maquina(nucleo_exe, sessao_exe, portal_real, gestor, tmp_path, raiz_de_teste)
    yield m
    m.fechar()


def _automacao_powershell(sessao, script: str) -> int:
    """Versão publicada com um pacote ZIP de verdade (``rodar.ps1``), o manifesto de PowerShell em segundo plano e o
    envelope assinado pela cadeia de teste com a ``entrada``. Devolve o ``version_id``."""
    return _automacao_com_pacote(sessao, {"type": "powershell-script", "path": "rodar.ps1"}, {"rodar.ps1": script.encode("utf-8")})


def _automacao_com_pacote(sessao, entrypoint: dict[str, Any], arquivos: dict[str, bytes],
                          etapas: list[dict[str, Any]] | None = None) -> int:
    """Versão publicada (segundo plano) com o ``entrypoint`` no manifesto e um pacote ZIP com ``arquivos``, assinada pela
    cadeia de teste com a ``entrada`` e a lista de arquivos. Devolve o ``version_id``."""
    from tests.db.confianca_de_teste import assinar_versao

    from infrastructure.storage import get_package_storage

    _, version_id = automacao(sessao)
    publicar(sessao, version_id)  # runtime e pacote publicados; a assinatura de verdade vem depois, com o ZIP
    manifesto = dict(sessao.execute(text("SELECT manifest FROM automation_versions WHERE id = :v"), {"v": version_id}).scalar_one())
    manifesto["entrypoint"] = entrypoint
    manifesto["execution"] = {"mode": "background"}
    if etapas is not None:
        manifesto["etapas"] = etapas
    sessao.execute(text("UPDATE automation_versions SET manifest = CAST(:m AS jsonb), entrypoint_type = :t,"
                        " entrypoint = CAST(:e AS jsonb) WHERE id = :v"),
                   {"m": json.dumps(manifesto), "t": entrypoint["type"], "e": json.dumps(entrypoint), "v": version_id})
    sessao.execute(text("UPDATE automation_manifests SET normalized_content = CAST(:m AS jsonb) WHERE automation_version_id = :v"),
                   {"m": json.dumps(manifesto), "v": version_id})
    sessao.commit()
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w", compression=zipfile.ZIP_DEFLATED) as zip_:
        for nome, dados in sorted(arquivos.items()):
            zip_.writestr(nome, dados)
    conteudo = memoria.getvalue()
    pacote, bucket, chave = sessao.execute(text(
        "SELECT p.id, s.bucket, s.object_key FROM automation_packages p JOIN stored_objects s ON s.id = p.stored_object_id"
        " WHERE p.automation_version_id = :v"), {"v": version_id}).one()
    caminho = get_package_storage().open_local_path(bucket, chave)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(conteudo)
    import hashlib

    sessao.execute(text("UPDATE automation_packages SET sha256 = :h, size_bytes = :n WHERE id = :p"),
                   {"h": hashlib.sha256(conteudo).hexdigest(), "n": len(conteudo), "p": pacote})
    sessao.commit()
    assinar_versao(sessao, version_id, conteudo)
    return version_id


def _pedir_e_ofertar(cliente, sessao, version_id: int, parametros: dict[str, Any] | None = None,
                    itens: list[dict[str, Any]] | None = None) -> tuple[str, str]:
    """Pedido pela Fila e a oferta ao Agent (o que o Celery faz), até a máquina aceitar. Devolve (execução, tentativa)."""
    from modules.dispatch.api.fila import despachar_agora

    pedido = cliente.post("/api/v1/fila/execucoes", json={"automation_version_id": version_id, "itens": itens or [],
                                                         "parametros": parametros or {"competencia": "11/2026"},
                                                         "prioridade": 0})
    assert pedido.status_code == 201, pedido.text
    execucao = pedido.json()["execution_id"] if "execution_id" in pedido.json() else pedido.json()["id"]

    def aceita() -> str | None:
        despachar_agora(sessao)
        ofertar_agora(sessao)
        sessao.expire_all()
        linha = sessao.execute(text(
            "SELECT a.id FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
            " WHERE t.execution_id = :e AND a.status NOT IN ('rejected', 'offer_rejected', 'expired')"
            " AND EXISTS (SELECT 1 FROM agent_commands c WHERE c.message_type = 'execution.commit'"
            "             AND c.payload->>'execution_attempt_id' = a.id)"), {"e": execucao}).first()
        return linha[0] if linha else None

    tentativa = esperar(aceita, 120, lambda: "a máquina não aceitou a oferta em 120 s")
    return execucao, tentativa


def _estado(sessao, tentativa: str) -> tuple[str, str, str]:
    sessao.expire_all()
    return tuple(sessao.execute(text(
        "SELECT e.status, t.status, a.status FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
        " JOIN orchestration_executions e ON e.id = t.execution_id WHERE a.id = :a"), {"a": tentativa}).one())


def _logs(sessao, tentativa: str) -> list[str]:
    """Os textos dos eventos ``log`` da automação que o Portal guardou para a tentativa (onde quer que estejam no payload)."""
    sessao.expire_all()
    textos: list[str] = []

    def achar(no: Any) -> None:
        if isinstance(no, dict):
            if no.get("type") == "log" and isinstance(no.get("payload"), dict) and "texto" in no["payload"]:
                textos.append(no["payload"]["texto"])
                return
            for valor in no.values():
                achar(valor)
        elif isinstance(no, list):
            for valor in no:
                achar(valor)

    for (payload,) in sessao.execute(text("SELECT payload FROM execution_events WHERE execution_attempt_id = :a"
                                          " ORDER BY event_sequence"), {"a": tentativa}):
        achar(payload)
    return textos


def _preparar_na_maquina(cliente, sessao, maquina, version_id: int, python: str | None = None) -> None:
    from modules.fleet.infrastructure.preparos import gravar_destinos
    from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado

    machine_id = sessao.scalar(text("SELECT machine_id FROM agents WHERE id = :a"),
                               {"a": maquina.nucleo.status()["agent_id"]})
    gravar_destinos(sessao, version_id, [machine_id], python=python)
    desejado = montar_estado_desejado(sessao)
    desejado.atualizar(machine_id)
    sessao.commit()
    avisar(desejado.agents_avisar)
    destinos = f"/api/v1/publicacao/versoes/{version_id}/destinos"
    esperar(lambda: any(m["id"] == machine_id and m["estado"] == "ok" for m in cliente.get(destinos).json()), 180,
            lambda: f"o Agent não preparou o pacote: {cliente.get(destinos).text}\n{maquina.nucleo.final_do_log()}")
    assert "execucao.iniciada" not in {e["evento"] for e in maquina.nucleo.eventos_do_log()}


def test_automacao_powershell_assinada_roda_de_ponta_a_ponta(cliente, sessao, maquina) -> None:
    version_id = _automacao_powershell(sessao, RODAR_OK)
    _preparar_na_maquina(cliente, sessao, maquina, version_id)
    _, tentativa = _pedir_e_ofertar(cliente, sessao, version_id)

    esperar(lambda: _estado(sessao, tentativa)[2] == "succeeded", 90,
            lambda: f"a tentativa não terminou: {_estado(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    assert _estado(sessao, tentativa) == ("succeeded", "succeeded", "succeeded")
    logs = _logs(sessao, tentativa)
    assert "ola do powershell: competencia 11/2026, 0 item(ns)" in logs, logs
    assert "linha no stderr" in logs, logs
    sessao.expire_all()
    artefatos = [r[0] for r in sessao.execute(text("SELECT name FROM artifacts WHERE execution_attempt_id = :a"), {"a": tentativa})]
    assert "resultado.txt" in artefatos, artefatos
    assert not (maquina.dados / "execucoes" / tentativa).exists()
    maquina.nucleo.conferir_contrato()
    eventos = [e["evento"] for e in maquina.nucleo.eventos_do_log()]
    assert {"execucao.oferta_aceita", "pacote.preparado", "execucao.iniciada", "execucao.fim"} <= set(eventos), eventos
    assert eventos.count("pacote.preparado") == 1, eventos
    print(f"\nPowerShell assinado: oferta aceita -> pacote conferido -> host de sessão -> {len(logs)} logs -> resultado.txt"
          " no Portal -> succeeded; pasta da tentativa apagada")


def _administrador(portal: Any, sessao) -> Any:
    """Um administrador de verdade, logado no Portal por HTTPS (parar pede a concessão de controlar)."""
    import uuid

    import httpx

    from modules.access.infrastructure.hashing.passwords import PasslibPasswordHasher
    from tests.db.portal_real import SENHA, contexto_tls

    email = f"adm-{uuid.uuid4().hex[:8]}@teste.invalid"
    sessao.execute(text("INSERT INTO users (name, email, password_hash, role_id, status, is_active)"
                        " SELECT 'Administrador de teste', :e, :h, id, 'active', true FROM roles WHERE slug = 'admin'"),
                   {"e": email, "h": PasslibPasswordHasher().hash(SENHA)})
    sessao.commit()
    adm = httpx.Client(base_url=portal.url, verify=contexto_tls(portal.ca), timeout=15)
    resposta = adm.post("/api/v1/auth/login", json={"email": email, "password": SENHA})
    assert resposta.status_code == 200, resposta.text
    adm.headers["Authorization"] = f"Bearer {resposta.json()['access_token']}"
    return adm


def test_cancelar_derruba_a_arvore_inteira(cliente, sessao, maquina, portal_real) -> None:
    version_id = _automacao_powershell(sessao, RODAR_LONGO)
    execucao, tentativa = _pedir_e_ofertar(cliente, sessao, version_id)

    def neto() -> int | None:
        for linha in _logs(sessao, tentativa):
            if linha and linha.startswith("neto "):
                return int(linha.split()[1])
        return None

    pid = esperar(neto, 60, lambda: f"o script não começou: {_logs(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    adm = _administrador(portal_real, sessao)
    try:
        resposta = adm.post(f"/api/v1/fila/execucoes/{execucao}/parar", json={"modo": "agora"})
    finally:
        adm.close()
    assert resposta.status_code in (200, 202), resposta.text

    esperar(lambda: _estado(sessao, tentativa)[2] in ("cancelled", "canceled"), 60,
            lambda: f"não cancelou: {_estado(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    vivo = subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/nh"], capture_output=True, text=True).stdout
    assert str(pid) not in vivo, vivo
    maquina.nucleo.conferir_contrato()
    print(f"\ncancelar agora: tentativa {_estado(sessao, tentativa)} e o neto (ping {pid}) morreu junto")


# ------------------------------------------------------------------------------- pasta local (Fase 5b, etapa 3)

class JanelaFalsa:
    """O lado da janela do Portal Biason no pipe dela (``ConexaoComONucleo``): linhas JSON, uma pergunta por vez (o
    arquivo do pipe é síncrono: ler e escrever ao mesmo tempo travaria)."""

    def __init__(self, nome: str) -> None:
        caminho = rf"\\.\pipe\{nome}"
        self.arquivo = esperar(lambda: self._abrir(caminho), 20, lambda: f"o pipe da janela {nome} não abriu")
        self._resto = b""

    @staticmethod
    def _abrir(caminho: str):
        try:
            return open(caminho, "r+b", buffering=0)  # noqa: SIM115 - fechado em fechar()
        except OSError:
            return None

    def enviar(self, mensagem: dict[str, Any]) -> None:
        self.arquivo.write((json.dumps(mensagem) + "\n").encode("utf-8"))

    def ler(self) -> dict[str, Any]:
        while b"\n" not in self._resto:
            pedaco = self.arquivo.read(65536)
            if not pedaco:
                raise EOFError("o núcleo fechou o pipe da janela")
            self._resto += pedaco
        linha, self._resto = self._resto.split(b"\n", 1)
        return json.loads(linha)

    def fechar(self) -> None:
        self.arquivo.close()


@pytest.mark.parametrize("parar_offline", [False, True])
def test_leitura_local_reabre_pipe_com_portal_fora_do_ar(
    cliente, sessao, nucleo_exe, sessao_exe, tmp_path, raiz_de_teste, parar_offline,
) -> None:
    from contextlib import closing

    from modules.access.infrastructure.authentication.tokens import JwtTokenIssuer
    from tests.db.portal_real import subir_portal

    with subir_portal(tmp_path) as portal:
        with closing(_administrador(portal, sessao)) as adm:
            maquina = Maquina(nucleo_exe, sessao_exe, portal, adm, tmp_path, raiz_de_teste)
            try:
                agent_id = maquina.nucleo.status()["agent_id"]
                administrador = adm.get("/api/v1/auth/me")
                administrador.raise_for_status()
                token = JwtTokenIssuer().create_access_token(str(administrador.json()["id"]), janela=agent_id)
                entrada = "application/rodar.ps1"
                exemplo = REPOSITORIO / "agent" / "exemplos" / "teste-agent-cancelamento"
                versao = _automacao_com_pacote(
                    sessao, {"type": "powershell-script", "path": entrada}, {entrada: (exemplo / entrada).read_bytes()},
                )
                _, tentativa = _pedir_e_ofertar(cliente, sessao, versao)
                esperar(lambda: _logs(sessao, tentativa), 60, maquina.nucleo.final_do_log)

                def iniciar() -> JanelaFalsa:
                    janela = JanelaFalsa(maquina.pipe_da_janela)
                    janela.enviar({"tipo": "ola", "versao": 1})
                    assert janela.ler()["tipo"] == "ok"
                    return janela

                def ler(janela: JanelaFalsa, acao: str, **campos: Any) -> dict[str, Any]:
                    id_ = os.urandom(16).hex()
                    tipo = "janela.parada.v1" if acao == "parar" else "janela.leitura.v1"
                    janela.enviar({"tipo": tipo, "id": id_, "acao": acao, **campos})
                    resposta = janela.ler()
                    assert resposta["tipo"] == "janela.leitura.resposta.v1" and resposta["id"] == id_
                    return resposta

                janela = iniciar()
                try:
                    assert ler(janela, "listar")["estado"] == "sem_acesso"
                    assert ler(janela, "autorizar", token=token)["estado"] == "ok"
                    assert ler(janela, "listar")["ativas"][0]["id"] == tentativa
                finally:
                    janela.fechar()

                portal.processo.terminate()
                portal.processo.wait(timeout=20)
                maquina.nucleo.esperar("sem_conexao")
                janela = iniciar()
                try:
                    def tem_pendencia() -> dict[str, Any] | None:
                        lista = ler(janela, "listar")
                        return lista if lista["ativas"][0]["pendente"] else None

                    lista = esperar(tem_pendencia, 15, maquina.nucleo.final_do_log)
                    assert lista["ativas"][0]["id"] == tentativa and lista["ativas"][0]["pendente"]
                    logs = ler(janela, "logs", tentativa=tentativa)
                    assert any(linha["texto"].startswith("Ainda executando:") for linha in logs["logs"]["linhas"]), logs
                    assert ler(janela, "logs", tentativa="outra-tentativa")["estado"] == "sem_acesso"
                    if parar_offline:
                        iniciado = next(e for e in maquina.nucleo.eventos_do_log() if e["evento"] == "execucao.iniciada"
                                        and e["dados"]["tentativa"] == tentativa)
                        pid = iniciado["dados"]["pid"]
                        assert ler(janela, "parar", tentativa="outra-tentativa")["estado"] == "sem_acesso"
                        assert ler(janela, "parar", tentativa=tentativa)["estado"] == "parando"
                        assert ler(janela, "parar", tentativa=tentativa)["estado"] in {"parando", "encerrada"}
                        esperar(lambda: any(t["id"] == tentativa and t["estado"] == "cancelada"
                                            for t in ler(janela, "listar")["historico"]), 15, maquina.nucleo.final_do_log)
                        vivo = subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/nh"], capture_output=True, text=True)
                        assert str(pid) not in vivo.stdout, vivo.stdout
                        portal.reiniciar()
                        esperar(lambda: _estado(sessao, tentativa)[2] == "cancelled", 45, maquina.nucleo.final_do_log)
                        fim = sessao.execute(text("SELECT result FROM execution_attempts WHERE id=:id"), {"id": tentativa}).scalar_one()
                        assert fim["parada_local"]["operador"] == str(administrador.json()["id"])
                        assert sessao.execute(text(
                            "SELECT count(*) FROM execution_events WHERE execution_attempt_id=:id"
                            " AND payload->'parada_local'->>'id'=:pedido"
                        ), {"id": tentativa, "pedido": fim["parada_local"]["id"]}).scalar_one() == 1
                        pedidos = [e for e in maquina.nucleo.eventos_do_log() if e["evento"] == "execucao.parada_local_pedida"]
                        assert len(pedidos) == 1
                    assert ler(janela, "esquecer")["estado"] == "sem_acesso"
                    assert ler(janela, "listar")["estado"] == "sem_acesso"
                finally:
                    janela.fechar()
            finally:
                maquina.fechar()


def test_pasta_local_roda_so_com_a_confirmacao_da_janela(cliente, sessao, maquina) -> None:
    """O Portal manda a oferta local; o núcleo recusa sem a confirmação da janela (LOCAL_NOT_CONFIRMED) e, confirmada,
    aceita, não baixa pacote, pede à janela que rode com o canal e o job, e fecha a tentativa pelo fim que ela devolve."""
    from modules.dispatch.api.fila import despachar_agora

    agent_id = maquina.nucleo.status()["agent_id"]
    eco = (REPOSITORIO / "agent" / "eco" / "automation.yaml").read_text(encoding="utf-8")
    registrada = cliente.post(f"/api/v1/janela/{agent_id}/pastas", json={"pasta": "eco-dev", "manifesto": eco})
    assert registrada.status_code == 201, registrada.text
    automacao = registrada.json()["automation_id"]
    machine_id = cliente.get(f"/api/v1/janela/{agent_id}").json()["maquina"]["id"]

    def pedir() -> str:
        pedido = cliente.post(f"/api/v1/automations/{automacao}/itens/pedir-execucao",
                              json={"chaves": [], "parametros": {}, "local": True, "maquina_id": machine_id})
        assert pedido.status_code == 201, pedido.text
        return pedido.json()["execution_id"]

    def recusa(execucao: str) -> str | None:
        despachar_agora(sessao)
        ofertar_agora(sessao)
        sessao.expire_all()
        return sessao.execute(text(
            "SELECT o.rejection_code FROM execution_offers o JOIN execution_attempts a ON a.id = o.execution_attempt_id"
            " JOIN task_executions t ON t.id = a.task_execution_id WHERE t.execution_id = :e AND o.rejection_code IS NOT NULL"),
            {"e": execucao}).scalar()

    janela = JanelaFalsa(maquina.pipe_da_janela)
    try:
        janela.enviar({"tipo": "ola", "versao": 1})
        assert janela.ler() == {"tipo": "ok"}

        # 1. Sem a confirmação da pessoa na janela, o Agent recusa: o Portal sozinho não faz rodar a pasta.
        primeira = pedir()
        codigo = esperar(lambda: recusa(primeira), 90, lambda: f"sem recusa\n{maquina.nucleo.final_do_log()}")
        assert codigo == "LOCAL_NOT_CONFIRMED"
        sessao.execute(text("UPDATE task_executions SET status = 'cancelled' WHERE execution_id = :e"), {"e": primeira})
        sessao.commit()

        # 2. Confirmada: aceita, sem pacote; a janela recebe o rodar com o canal e o job e devolve o fim.
        janela.enviar({"tipo": "confirmar", "automation_id": str(automacao)})
        assert janela.ler() == {"tipo": "confirmado", "automation_id": str(automacao)}
        segunda = pedir()
        import threading

        rodar: dict[str, Any] = {}
        leitor = threading.Thread(target=lambda: rodar.update(janela.ler()), daemon=True)
        leitor.start()

        def chegou() -> bool:
            despachar_agora(sessao)
            ofertar_agora(sessao)
            return not leitor.is_alive()

        esperar(chegou, 120, lambda: f"a janela não recebeu o rodar\n{maquina.nucleo.final_do_log()}")
        assert rodar["tipo"] == "rodar" and rodar["automation_id"] == str(automacao), rodar
        ambiente = rodar["ambiente"]
        assert ambiente["PORTAL_MODO"] == "agente" and ambiente["AUTOMATION_EVENTS_PIPE"] and ambiente["AUTOMATION_EVENTS_TOKEN"]
        job = json.loads(Path(ambiente["PORTAL_JOB_ARQUIVO"]).read_text(encoding="utf-8"))
        assert job["execucao_id"] == segunda and job["tentativa"] == rodar["id"]
        processo = subprocess.Popen(["cmd.exe", "/c", "exit 0"], env={**os.environ, **ambiente})
        janela.enviar({"tipo": "lancado", "id": rodar["id"], "pid": processo.pid})
        janela.enviar({"tipo": "terminou", "id": rodar["id"], "codigo": processo.wait(timeout=30), "motivo": "normal"})

        esperar(lambda: _estado(sessao, rodar["id"])[2] == "succeeded", 60,
                lambda: f"a tentativa local não terminou: {_estado(sessao, rodar['id'])}\n{maquina.nucleo.final_do_log()}")
        assert _estado(sessao, rodar["id"]) == ("succeeded", "succeeded", "succeeded")
        assert not (maquina.dados / "execucoes" / rodar["id"]).exists()
        eventos = [e["evento"] for e in maquina.nucleo.eventos_do_log()]
        assert "pacote.preparado" not in eventos and {"janela.confirmado", "janela.lancado", "execucao.fim"} <= set(eventos), eventos
        maquina.nucleo.conferir_contrato()
    finally:
        janela.fechar()
    print("\npasta local: recusada sem a confirmação (LOCAL_NOT_CONFIRMED); confirmada -> rodar na janela com o canal"
          " -> succeeded, sem pacote")


# ------------------------------------------------------------------------------------------- Python (etapa 2)

RODAR_PY = """import os
import sys

from portal_automacoes import Automacao, job_atual


def main() -> None:
    job = job_atual()
    with Automacao.conectar(versao_automacao="2.0.0") as a:
        with a.etapa("iniciar"):
            a.log(f"ola do python {sys.version.split()[0]}: competencia {job['parametros']['competencia']}")
            a.log(f"isolado={sys.flags.isolated} sem_pycache={sys.dont_write_bytecode} venv={sys.prefix != sys.base_prefix}")
        with open(os.path.join(os.environ["AUTOMATION_ARTIFACTS_PATH"], "saida.txt"), "w", encoding="utf-8") as arquivo:
            arquivo.write("feito pelo python")


if __name__ == "__main__":
    main()
"""


@pytest.fixture(scope="session")
def wheels_do_sdk(tmp_path_factory) -> Path:
    """O SDK e as dependências dele como wheels (o que vai no pacote de uma automação Python)."""
    pasta = tmp_path_factory.mktemp("wheels_do_sdk")
    resultado = subprocess.run([sys.executable, "-m", "pip", "wheel", f"{REPOSITORIO / 'sdk' / 'python'}[imagens]", "-w", str(pasta),
                                "--disable-pip-version-check", "-q"], capture_output=True, text=True, timeout=600)
    if resultado.returncode != 0 or not list(pasta.glob("portal_automacoes_sdk-*.whl")):
        pytest.skip(f"não deu para montar as wheels do SDK (PyPI ou cache do pip): {resultado.stderr[-500:]}")
    return pasta


@pytest.fixture(scope="session")
def python_assinado() -> str:
    """O Python deste PC (o do backend), publicado como runtime ``python`` pela ferramenta de verdade
    (``assinar-runtime``), assinado com a chave de conteúdo de teste na pasta de runtimes da suíte."""
    import platform

    from tests.db.confianca_de_teste import CONTEUDO

    sys.path.insert(0, str(REPOSITORIO / "tools" / "publicacao"))
    sys.path.insert(0, str(REPOSITORIO / "tools" / "raiz"))
    import publicacao  # noqa: PLC0415 - a ferramenta do repositório

    versao = platform.python_version()
    destino = Path(os.environ["AGENT_RUNTIMES_DIR"]) / "python" / versao
    if not (destino / publicacao.NOME_DO_ENVELOPE).exists():
        publicacao.assinar_runtime(Path(sys.base_prefix), versao, CONTEUDO, destino)
    return versao


def _pacote_python(wheels: Path, versao: str) -> dict[str, bytes]:
    import hashlib

    arquivos = {"eco_teste/__init__.py": b"", "eco_teste/__main__.py": RODAR_PY.encode("utf-8"),
                ".python-version": f"{versao}\n".encode("ascii")}
    linhas = []
    for wheel in sorted(wheels.glob("*.whl")):
        dados = wheel.read_bytes()
        arquivos[f"wheels/{wheel.name}"] = dados
        nome, versao_da_wheel = wheel.name.split("-")[:2]
        linhas.append(f"{nome.replace('_', '-')}=={versao_da_wheel} --hash=sha256:{hashlib.sha256(dados).hexdigest()}")
    arquivos["requirements.txt"] = ("\n".join(linhas) + "\n").encode("utf-8")
    return arquivos


def test_automacao_python_roda_isolada_no_venv_da_versao(cliente, sessao, maquina, wheels_do_sdk, python_assinado) -> None:
    version_id = _automacao_com_pacote(sessao, {"type": "python-module", "module": "eco_teste"},
                                       _pacote_python(wheels_do_sdk, python_assinado))
    _preparar_na_maquina(cliente, sessao, maquina, version_id, python_assinado)
    assert list((maquina.dados / "ambientes").glob("*.pronto"))
    _, tentativa = _pedir_e_ofertar(cliente, sessao, version_id)

    esperar(lambda: _estado(sessao, tentativa)[2] in ("succeeded", "failed"), 300,
            lambda: f"a tentativa não terminou: {_estado(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    assert _estado(sessao, tentativa) == ("succeeded", "succeeded", "succeeded"), maquina.nucleo.final_do_log()
    logs = _logs(sessao, tentativa)
    assert f"ola do python {python_assinado}: competencia 11/2026" in logs, logs
    assert "isolado=1 sem_pycache=True venv=True" in logs, logs
    sessao.expire_all()
    artefatos = [r[0] for r in sessao.execute(text("SELECT name FROM artifacts WHERE execution_attempt_id = :a"), {"a": tentativa})]
    assert "saida.txt" in artefatos, artefatos
    chave = next(p for p in (maquina.dados / "automacoes").iterdir() if p.is_dir())
    pasta_da_versao = next(p for p in chave.iterdir() if p.is_dir() and not p.name.startswith("."))
    prontos = list((maquina.dados / "ambientes").glob("*.pronto"))  # o venv fica em ambientes\<hash> (caminho curto)
    assert len(prontos) == 1, prontos
    # Agent 0.5.0 (ADR-063): o marcador é a identidade do ambiente, conferida a cada uso (Python, runtime, dependências).
    identidade = json.loads(prontos[0].read_text(encoding="utf-8"))
    assert identidade["formato"] == "biason-ambiente/1" and identidade["python"] == python_assinado, identidade
    assert identidade["modulo"] == "eco_teste" and len(identidade["runtime_sha256"]) == 64, identidade
    assert len(prontos[0].stem) == 12
    assert not list((pasta_da_versao / "pacote").rglob("__pycache__")), "a automação gravou na pasta conferida"
    assert (maquina.dados / "runtimes" / "python" / python_assinado / "python.exe").is_file()
    eventos = [e["evento"] for e in maquina.nucleo.eventos_do_log()]
    assert {"runtime.preparado", "python.venv_pronto", "execucao.iniciada", "execucao.fim"} <= set(eventos), eventos
    maquina.nucleo.conferir_contrato()

    # Segunda execução da mesma versão: o venv já está pronto (não monta de novo) e roda igual.
    _, segunda = _pedir_e_ofertar(cliente, sessao, version_id)
    esperar(lambda: _estado(sessao, segunda)[2] in ("succeeded", "failed"), 120,
            lambda: f"a segunda tentativa não terminou: {_estado(sessao, segunda)}\n{maquina.nucleo.final_do_log()}")
    assert _estado(sessao, segunda)[2] == "succeeded", maquina.nucleo.final_do_log()
    eventos = [e["evento"] for e in maquina.nucleo.eventos_do_log()]
    assert eventos.count("python.venv_pronto") == 1, eventos
    print(f"\nPython {python_assinado} assinado -> runtime conferido -> venv da versão com {len(list(wheels_do_sdk.glob('*.whl')))}"
          f" wheels -> python -I -B pelo SDK -> {len(logs)} logs -> saida.txt -> succeeded; 2a vez sem montar de novo")


FALHA_PY = """from portal_automacoes import Automacao

with Automacao.conectar(versao_automacao="2.0.0") as a:
    with a.etapa("iniciar"):
        a.log("antes de falhar")
        raise RuntimeError("falhou de propósito")
"""


def test_automacao_python_que_falha_fecha_como_falha_com_o_erro(cliente, sessao, maquina, wheels_do_sdk, python_assinado) -> None:
    """A automação declara "erro" pelo SDK e sai com código 1: o fim vai ao Portal com o erro (o contrato exige)."""
    arquivos = {**_pacote_python(wheels_do_sdk, python_assinado), "eco_teste/__main__.py": FALHA_PY.encode("utf-8")}
    version_id = _automacao_com_pacote(sessao, {"type": "python-module", "module": "eco_teste"}, arquivos)
    _, tentativa = _pedir_e_ofertar(cliente, sessao, version_id)
    esperar(lambda: _estado(sessao, tentativa)[2] not in ("committed", "preparing", "running"), 300,
            lambda: f"não terminou: {_estado(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    sessao.expire_all()
    status, codigo, mensagem = sessao.execute(text("SELECT status, error_code, error_message FROM execution_attempts WHERE id = :a"),
                                              {"a": tentativa}).one()
    assert status == "failed" and codigo == "AUTOMATION_ERROR", (status, codigo, mensagem)
    assert "falhou de propósito" in (mensagem or ""), mensagem
    assert mensagem == "falhou de propósito", mensagem  # o resumo do SDK, sem o fim da saída (UTF-8 inteiro)
    assert not [e for e in maquina.nucleo.eventos_do_log() if e["evento"] == "portal.erro"]
    print(f"\nPython que falha: {status} {codigo}: {mensagem}")


# ------------------------------------------------------------------------------------------- Eco (etapa 3)

SEGREDO = "Senha-Do-Eco-2026!"


def _automacao_eco(sessao, wheels: Path, versao_do_python: str, tmp_path: Path) -> int:
    """O eco do repositório, montado pelo montar.py dele (com as wheels da suíte) e publicado como uma versão."""
    import yaml

    sys.path.insert(0, str(REPOSITORIO / "agent" / "eco"))
    import montar  # noqa: PLC0415 - o montador do eco

    pacote = montar.montar(tmp_path / "eco.zip", versao_do_python, wheels)
    with zipfile.ZipFile(pacote) as zip_:
        arquivos = {nome: zip_.read(nome) for nome in zip_.namelist()}
    manifesto = yaml.safe_load(arquivos["automation.yaml"])
    return _automacao_com_pacote(sessao, manifesto["entrypoint"], arquivos, etapas=manifesto["etapas"])


def _segredo_ligado(cliente, sessao, version_id: int) -> str:
    import uuid

    chave = f"eco.senha_{uuid.uuid4().hex[:6]}"
    criado = cliente.post("/api/v1/secrets", json={"key": chave, "name": "Senha do eco", "value": SEGREDO})
    assert criado.status_code == 201, criado.text
    automation_id = sessao.execute(text("SELECT automation_id FROM automation_versions WHERE id = :v"), {"v": version_id}).scalar_one()
    ligado = cliente.post(f"/api/v1/segredos/da-automacao/{automation_id}/{criado.json()['secret']['id']}")
    assert ligado.status_code == 204, ligado.text
    return chave


def _tentativas(sessao, execucao: str) -> list[tuple[str, str]]:
    sessao.expire_all()
    return [tuple(linha) for linha in sessao.execute(text(
        "SELECT a.id, a.status FROM execution_attempts a JOIN task_executions t ON t.id = a.task_execution_id"
        " WHERE t.execution_id = :e AND a.status NOT IN ('rejected', 'offer_rejected', 'expired') ORDER BY a.id"), {"e": execucao})]


def test_eco_segredo_mascarado_email_prints_cifrados_e_arquivo(cliente, sessao, maquina, wheels_do_sdk, python_assinado,
                                                                tmp_path, request) -> None:
    """Dois itens viram dois jobs (um por item): as duas tentativas de segundo plano rodam juntas na máquina, e o venv
    da versão é montado uma vez só."""
    version_id = _automacao_eco(sessao, wheels_do_sdk, python_assinado, tmp_path)
    chave = _segredo_ligado(cliente, sessao, version_id)
    # Domínio só deste teste, tirado no fim (o banco é da suíte: test_correio espera a lista sem ele).
    assert cliente.post("/api/v1/emails/dominios", json={"dominio": "eco-teste.com.br"}).status_code in (200, 201)
    request.addfinalizer(lambda: cliente.delete("/api/v1/emails/dominios/eco-teste.com.br"))
    execucao, _ = _pedir_e_ofertar(cliente, sessao, version_id,
                                   parametros={"segredo": chave, "email_para": "eco@eco-teste.com.br"},
                                   itens=[{"chave": "101", "rotulo": "Empresa 101"}, {"chave": "102", "rotulo": "Empresa 102"}])

    def terminaram() -> bool:
        tentativas = _tentativas(sessao, execucao)
        return len(tentativas) == 2 and all(situacao in ("succeeded", "failed") for _, situacao in tentativas)

    esperar(terminaram, 300, lambda: f"as tentativas não terminaram: {_tentativas(sessao, execucao)}\n{maquina.nucleo.final_do_log()}")
    tentativas = [t for t, _ in _tentativas(sessao, execucao)]
    assert [s for _, s in _tentativas(sessao, execucao)] == ["succeeded", "succeeded"], maquina.nucleo.final_do_log()
    logs = [linha for t in tentativas for linha in _logs(sessao, t)]
    assert logs.count("eco do segredo (valor): ***") == 2, logs
    assert any(linha.startswith("e-mail pelo Portal: ") for linha in logs), logs

    # O valor do segredo não chegou ao Portal (eventos), nem ao log do Agent, nem à fila em disco.
    sessao.expire_all()
    eventos = json.dumps([p for (p,) in sessao.execute(text("SELECT payload FROM execution_events WHERE execution_attempt_id = ANY(:a)"),
                                                        {"a": tentativas})])
    assert SEGREDO not in eventos
    for arquivo in [*maquina.dados.joinpath("logs").glob("*"), *maquina.dados.joinpath("estado").glob("fila*")]:
        assert SEGREDO.encode() not in arquivo.read_bytes(), arquivo
    entregas = sessao.execute(text("SELECT actor_type FROM audit_events WHERE action = 'segredo.entregue'"
                                   " AND metadata->>'tentativa' = ANY(:a)"), {"a": tentativas}).scalars().all()
    assert entregas == ["agent", "agent"], entregas

    # Um print por item e o arquivo de cada job chegaram; as pastas cifradas sumiram.
    nomes = [r[0] for r in sessao.execute(text("SELECT name FROM artifacts WHERE execution_attempt_id = ANY(:a)"), {"a": tentativas})]
    assert len([n for n in nomes if n.startswith("passos/") and n.endswith(".jpg")]) == 2, nomes
    assert nomes.count("eco.txt") == 2, nomes
    assert not any((maquina.dados / "cifrados" / t).exists() for t in tentativas)
    emails = sessao.execute(text("SELECT situacao FROM emails WHERE execution_id = :e"), {"e": execucao}).scalars().all()
    assert len(emails) == 1 and emails[0] in ("na_fila", "enviado", "falhou"), emails  # chave "eco": um por execução

    # Juntas: a segunda começou antes de a primeira terminar; o venv foi montado uma vez.
    eventos_do_agent = maquina.nucleo.eventos_do_log()
    inicios = {e["dados"]["tentativa"]: e["em"] for e in eventos_do_agent if e["evento"] == "execucao.iniciada"}
    fins = {e["dados"]["tentativa"]: e["em"] for e in eventos_do_agent if e["evento"] == "execucao.fim"}
    assert max(inicios.values()) < min(fins.values()), (inicios, fins)
    assert [e["evento"] for e in eventos_do_agent].count("python.venv_pronto") == 1
    maquina.nucleo.conferir_contrato()
    print(f"\neco: 2 jobs juntos (venv montado 1 vez), segredo como *** (Portal, log do Agent e fila), e-mail {emails[0]},"
          f" 2 prints cifrados -> Portal, eco.txt; {len(logs)} logs")


def test_eco_para_depois_do_item(cliente, sessao, maquina, portal_real, wheels_do_sdk, python_assinado, tmp_path) -> None:
    version_id = _automacao_eco(sessao, wheels_do_sdk, python_assinado, tmp_path)
    execucao, tentativa = _pedir_e_ofertar(cliente, sessao, version_id, parametros={"espera_s": 8},
                                           itens=[{"chave": str(n)} for n in (201, 202, 203)])
    esperar(lambda: any(linha.startswith("eco ") for linha in _logs(sessao, tentativa)), 300,
            lambda: f"o eco não começou: {_estado(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    adm = _administrador(portal_real, sessao)
    try:
        resposta = adm.post(f"/api/v1/fila/execucoes/{execucao}/parar", json={"modo": "apos_item"})
    finally:
        adm.close()
    assert resposta.status_code in (200, 202), resposta.text

    esperar(lambda: _estado(sessao, tentativa)[2] not in ("committed", "preparing", "running"), 120,
            lambda: f"não terminou: {_estado(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    logs = _logs(sessao, tentativa)
    assert "parado depois do item, como pedido" in logs, logs
    sessao.expire_all()
    concluidos = sessao.execute(text(
        "SELECT count(*) FROM execution_events WHERE execution_attempt_id = :a AND payload::text LIKE '%item.concluido%'"),
        {"a": tentativa}).scalar_one()
    assert 1 <= concluidos < 3, concluidos
    print(f"\neco parado depois do item: {concluidos} de 3 itens, tentativa {_estado(sessao, tentativa)}")


# ------------------------------------------------------------------------------------------- Chromium no Job Object (P3)

NAVEGADORES = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
CHROMIUM = NAVEGADORES / "chromium-1248"  # o do Playwright 1.64 (o dos testes de tela deste repositório)

CHROMIUM_PY = """import os
import sys
import time

from portal_automacoes import Automacao, job_atual

parametros = job_atual()["parametros"]
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = parametros["navegadores"]
from playwright.sync_api import sync_playwright  # noqa: E402

with Automacao.conectar(versao_automacao="2.0.0") as a:
    with a.etapa("iniciar"):
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            pagina = navegador.new_page()
            pagina.set_content("<title>ola do chromium</title><h1 style='color:#123'>Portal Biason</h1><p>teste do job</p>")
            a.log(f"chromium {navegador.version}: {pagina.title()}")
            a.passo("chromium aberto", tipo="abriu", imagem=pagina.screenshot())
            a.log("chromium esperando")
            time.sleep(float(parametros.get("espera_s") or 0))
            navegador.close()
"""


@pytest.fixture(scope="session")
def wheels_com_playwright(wheels_do_sdk, tmp_path_factory) -> Path:
    """As wheels do SDK e o Playwright 1.64 (o que casa com o Chromium 1248 que os testes de tela já baixaram)."""
    if not (CHROMIUM / "chrome-win64" / "chrome.exe").is_file():
        pytest.skip(f"sem o Chromium do Playwright em {CHROMIUM} (os testes de tela do frontend baixam)")
    pasta = tmp_path_factory.mktemp("wheels_com_playwright")
    for wheel in wheels_do_sdk.glob("*.whl"):
        shutil.copy2(wheel, pasta / wheel.name)
    resultado = subprocess.run([sys.executable, "-m", "pip", "download", "playwright==1.64.1", "--only-binary", ":all:",
                                "--platform", "win_amd64", "--python-version", "312", "--implementation", "cp",
                                "-d", str(pasta), "--disable-pip-version-check", "-q"],
                               capture_output=True, text=True, timeout=900)
    if resultado.returncode != 0:
        pytest.skip(f"não deu para baixar o Playwright (PyPI ou cache do pip): {resultado.stderr[-500:]}")
    return pasta


def _chromiums() -> dict[int, str]:
    """Os processos do Chromium do Playwright rodando agora (PID -> linha de comando)."""
    saida = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='chrome-headless-shell.exe'\""
                            " | ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)\" }"],
                           capture_output=True, text=True, timeout=60).stdout
    processos = {}
    for linha in saida.splitlines():
        pid, _, caminho = linha.partition("|")
        if pid.strip().isdigit() and str(NAVEGADORES).lower() in caminho.lower():
            processos[int(pid)] = caminho
    return processos


def test_chromium_do_playwright_roda_no_job_object_e_cancelar_derruba_todos(cliente, sessao, maquina, portal_real,
                                                                             wheels_com_playwright, python_assinado) -> None:
    """P3: o Chromium do Playwright (com o sandbox dele, que cria jobs próprios) sobe dentro do Job Object do host de
    sessão, tira o print que chega ao Portal, e "cancelar agora" derruba o navegador inteiro: nenhum processo escapa."""
    antes = set(_chromiums())
    arquivos = {**_pacote_python(wheels_com_playwright, python_assinado), "eco_teste/__main__.py": CHROMIUM_PY.encode("utf-8")}
    version_id = _automacao_com_pacote(sessao, {"type": "python-module", "module": "eco_teste"}, arquivos)
    execucao, tentativa = _pedir_e_ofertar(cliente, sessao, version_id,
                                           parametros={"navegadores": str(NAVEGADORES), "espera_s": 300})

    esperar(lambda: "chromium esperando" in _logs(sessao, tentativa), 300,
            lambda: f"o Chromium não abriu: {_estado(sessao, tentativa)} {_logs(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    logs = _logs(sessao, tentativa)
    assert any(linha.startswith("chromium ") and linha.endswith(": ola do chromium") for linha in logs), logs
    do_teste = set(_chromiums()) - antes
    assert len(do_teste) >= 2, f"o Chromium deveria ter vários processos (navegador, GPU, renderer): {do_teste}"
    esperar(lambda: any(n.startswith("passos/") for n in (r[0] for r in sessao.execute(
        text("SELECT name FROM artifacts WHERE execution_attempt_id = :a"), {"a": tentativa}))), 60,
        lambda: "o print do Chromium não chegou ao Portal")

    adm = _administrador(portal_real, sessao)
    try:
        resposta = adm.post(f"/api/v1/fila/execucoes/{execucao}/parar", json={"modo": "agora"})
    finally:
        adm.close()
    assert resposta.status_code in (200, 202), resposta.text
    esperar(lambda: _estado(sessao, tentativa)[2] in ("cancelled", "canceled"), 120,
            lambda: f"não cancelou: {_estado(sessao, tentativa)}\n{maquina.nucleo.final_do_log()}")
    esperar(lambda: not (set(_chromiums()) & do_teste), 30,
            lambda: f"processos do Chromium escaparam do job: {set(_chromiums()) & do_teste}")
    maquina.nucleo.conferir_contrato()
    print(f"\nChromium do Playwright no Job Object: {len(do_teste)} processos, print no Portal; cancelar agora derrubou todos")


def test_pasta_assinada_o_portal_aciona_sem_confirmacao_e_a_janela_recebe_o_assinado(cliente, sessao, maquina) -> None:
    """Fase 5c: assinada a pasta (chave de conteúdo da cadeia de teste), o próprio Portal pede a execução; o núcleo de
    verdade confere o envelope pela raiz dele e manda a janela rodar com os arquivos e a entrada assinados, sem pedir
    confirmação. A janela (simulada) confere e lança; a tentativa fecha pelo fim que ela devolve."""
    import hashlib
    import threading

    from modules.dispatch.api.fila import despachar_agora
    from modules.shared.infrastructure import confianca
    from tests.db.confianca_de_teste import CONTEUDO, garantir_declaracao, key_id

    garantir_declaracao(sessao)
    sessao.commit()
    agent_id = maquina.nucleo.status()["agent_id"]
    eco = (REPOSITORIO / "agent" / "eco" / "automation.yaml").read_text(encoding="utf-8")
    automacao = cliente.post(f"/api/v1/janela/{agent_id}/pastas", json={"pasta": "eco-dev", "manifesto": eco}).json()["automation_id"]
    arquivos = [{"caminho": "automation.yaml", "sha256": hashlib.sha256(eco.encode()).hexdigest(), "tamanho": len(eco.encode())}]
    base = f"/api/v1/janela/{agent_id}/pastas/{automacao}/assinatura"
    pedido = cliente.post(f"{base}/pedido", json={"manifesto": eco, "arquivos": arquivos})
    assert pedido.status_code == 201, pedido.text
    manifesto = pedido.json()["manifesto"]
    envelope = confianca.montar_envelope(manifesto, [{"key_id": key_id(CONTEUDO), "assinatura": confianca.assinar(CONTEUDO, manifesto)}])
    assert cliente.post(base, json={"versao_id": pedido.json()["versao_id"], "envelope": envelope}).status_code == 201

    janela = JanelaFalsa(maquina.pipe_da_janela)
    try:
        janela.enviar({"tipo": "ola", "versao": 1})
        assert janela.ler() == {"tipo": "ok"}
        # O Portal pede (Executar do Portal, sem máquina e sem "local"): nenhuma confirmação na janela.
        pedir = cliente.post(f"/api/v1/automations/{automacao}/itens/pedir-execucao", json={"chaves": [], "parametros": {}})
        assert pedir.status_code == 201, pedir.text
        rodar: dict[str, Any] = {}
        leitor = threading.Thread(target=lambda: rodar.update(janela.ler()), daemon=True)
        leitor.start()

        def chegou() -> bool:
            despachar_agora(sessao)
            ofertar_agora(sessao)
            return not leitor.is_alive()

        esperar(chegou, 120, lambda: f"a janela não recebeu o rodar\n{maquina.nucleo.final_do_log()}")
        assert rodar["tipo"] == "rodar" and rodar["automation_id"] == str(automacao), rodar
        assert rodar["assinada"]["arquivos"] == manifesto["arquivos"]
        assert rodar["assinada"]["entrada"] == {"modo": "segundo_plano", "tipo": "python-module", "modulo": "eco"}
        processo = subprocess.Popen(["cmd.exe", "/c", "exit 0"], env={**os.environ, **rodar["ambiente"]})
        janela.enviar({"tipo": "lancado", "id": rodar["id"], "pid": processo.pid})
        janela.enviar({"tipo": "terminou", "id": rodar["id"], "codigo": processo.wait(timeout=30), "motivo": "normal"})
        esperar(lambda: _estado(sessao, rodar["id"])[2] == "succeeded", 60,
                lambda: f"a tentativa não terminou: {_estado(sessao, rodar['id'])}\n{maquina.nucleo.final_do_log()}")
        eventos = [e["evento"] for e in maquina.nucleo.eventos_do_log()]
        assert "execucao.pasta_assinada" in eventos and "janela.confirmado" not in eventos, eventos
        maquina.nucleo.conferir_contrato()
    finally:
        janela.fechar()
    print("\npasta assinada: o Portal pediu, o núcleo conferiu a cadeia, a janela recebeu os arquivos e a entrada assinados -> succeeded")
