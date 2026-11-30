"""Fase 3 do Agent novo: o núcleo .NET de verdade (``agent/src/Biason.Agent.Core``) contra um Portal de verdade.

Portal num subprocesso (uvicorn em HTTPS com a CA de teste, saída estrita do gateway, banco descartável;
``tests/db/portal_real.py``). O núcleo roda como o vigia o sobe (``--parar-quando-entrada-fechar``), cada um com a sua
pasta de dados temporária e um IP de origem próprio (o cadastro aceita 5 pedidos novos por IP por hora). O
administrador age por HTTPS com login real de um papel que só gerencia Máquinas.

1. Cadastra e fica pendente (o código de conferência aparece no ``status.json``); aprovado com esse código, conecta,
   manda sinal de vida e capacidades; parado e iniciado de novo, volta com a mesma identidade (sem cadastro novo) e
   outra instância; revogado, cai na hora e fica "revogado".
2. Clone da identidade fraca (a pasta copiada para outra "máquina"): as duas instâncias se derrubam e o Portal põe a
   identidade em quarentena; as duas ficam "quarentena".
3. Identidade no TPM (só onde há TPM): nasce forte, sobrevive ao reinício do núcleo e a desinstalação apaga a chave.

Nada do que o Agent manda pode sair do contrato: o log dele não pode ter ``portal.erro``.

Rodar só este arquivo (em ``backend/``)::

    .venv\\Scripts\\python.exe -m pytest -q -p no:cacheprovider -W ignore tests/db/test_agent_dotnet.py -s
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.db.portal_real import entrar, ip_de_maquina
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse

pytestmark = pytest.mark.skipif(sys.platform != "win32" or shutil.which("dotnet") is None,
                                reason="o Agent .NET é só para Windows e precisa do SDK do .NET")

REPOSITORIO = Path(__file__).resolve().parents[3]
PROJETO = REPOSITORIO / "agent" / "src" / "Biason.Agent.Core" / "Biason.Agent.Core.csproj"
# Quem aprova em Máquinas e confere o Agent na tela Agents (só ver).
GERENCIA_MAQUINAS = '{"maquinas": "gerenciar", "agents": "ver"}'


@pytest.fixture(scope="session")
def nucleo_exe(tmp_path_factory) -> Path:
    """Compila o núcleo uma vez para a sessão de testes, numa pasta temporária."""
    saida = tmp_path_factory.mktemp("nucleo_dotnet")
    resultado = subprocess.run(["dotnet", "build", str(PROJETO), "-c", "Debug", "-warnaserror", "-nologo", "-o", str(saida)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert resultado.returncode == 0, resultado.stdout[-4000:] + resultado.stderr[-2000:]
    exe = saida / "PortalBiason.Nucleo.exe"
    assert exe.is_file()
    return exe


@pytest.fixture
def gestor(portal_real, sessao):
    cliente = entrar(portal_real, sessao, GERENCIA_MAQUINAS)
    yield cliente
    cliente.close()


class Nucleo:
    """Um núcleo rodando, como o vigia sobe: para quando a entrada padrão fecha."""

    def __init__(self, exe: Path, portal: Any, pasta: Path, nome: str, ip: str, *extras: str) -> None:
        self.pasta = pasta
        self.nome = nome
        comando = [str(exe), "--portal", portal.url, "--ca", portal.ca, "--dados", str(pasta), "--nome", nome,
                   "--x-forwarded-for", ip, "--parar-quando-entrada-fechar", *extras]
        self.processo = subprocess.Popen(comando, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def status(self) -> dict[str, Any]:
        try:
            return json.loads((self.pasta / "status" / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def esperar(self, situacao: str, timeout: float = 30.0) -> dict[str, Any]:
        def chegou() -> dict[str, Any] | None:
            atual = self.status()
            return atual if atual.get("situacao") == situacao else None

        return esperar(chegou, timeout, lambda: f"{self.nome} não chegou a {situacao!r}: {self.status()}\n{self.final_do_log()}")

    def parar(self, timeout: float = 15.0) -> int:
        """Como o vigia pede: fecha a entrada padrão e espera sair."""
        if self.processo.poll() is None:
            self.processo.stdin.close()
            try:
                self.processo.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.processo.kill()
                self.processo.wait(timeout=10)
                raise AssertionError(f"{self.nome} não parou em {timeout}s ao fechar a entrada")
        return self.processo.returncode

    def matar(self) -> None:
        if self.processo.poll() is None:
            self.processo.kill()
            self.processo.wait(timeout=10)

    def eventos_do_log(self) -> list[dict[str, Any]]:
        linhas: list[dict[str, Any]] = []
        for arquivo in sorted((self.pasta / "logs").glob("nucleo-*.jsonl")):
            for linha in arquivo.read_text(encoding="utf-8").splitlines():
                if linha.strip():
                    linhas.append(json.loads(linha))
        return linhas

    def final_do_log(self) -> str:
        return "\n".join(json.dumps(e, ensure_ascii=False) for e in self.eventos_do_log()[-15:])

    def conferir_contrato(self) -> None:
        """Nada do que o Agent mandou foi recusado pelo Portal, e o log não tem token de sessão."""
        eventos = self.eventos_do_log()
        recusas = [e for e in eventos if e["evento"] in ("portal.erro", "conexao.grande_demais", "comando.sem_bloco")]
        assert recusas == [], recusas
        texto = json.dumps(eventos)
        assert "ast_" not in texto and "BEGIN" not in texto


def esperar(condicao: Callable[[], Any], timeout: float, mensagem: Callable[[], str]) -> Any:
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        valor = condicao()
        if valor:
            return valor
        time.sleep(0.2)
    raise AssertionError(mensagem())


def _pedido(gestor, codigo: str) -> dict[str, Any]:
    """O pedido pendente em Máquinas com o código que a máquina mostra (como o administrador confere)."""
    resposta = gestor.get("/api/v1/agents/cadastros")
    assert resposta.status_code == 200, resposta.text
    return next(p for p in resposta.json()["cadastros"] if p["codigo_conferencia"] == codigo)


def _aprovar(gestor, nucleo: Nucleo, status: dict[str, Any]) -> dict[str, Any]:
    pedido = _pedido(gestor, status["codigo_de_conferencia"])
    resposta = gestor.post(f"/api/v1/agents/cadastros/{pedido['id']}/aprovar",
                           json={"codigo_conferencia": status["codigo_de_conferencia"], "nova_maquina": {"nome": nucleo.nome},
                                 "tipo": "dedicada"})
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def _nome() -> str:
    return f"DOTNET-{os.urandom(4).hex().upper()}"


def test_cadastra_pendente_aprovado_conecta_reinicia_e_cai_ao_revogar(portal_real, gestor, nucleo_exe, tmp_path) -> None:
    nome, ip = _nome(), ip_de_maquina()
    nucleo = Nucleo(nucleo_exe, portal_real, tmp_path / "maquina", nome, ip, "--identidade", "software")
    try:
        pendente = nucleo.esperar("pendente")
        assert pendente["identidade"] == "fraca" and pendente["nome_da_maquina"] == nome
        codigo, agent_id = pendente["codigo_de_conferencia"], pendente["agent_id"]
        assert len(codigo) == 11 and codigo[5] == "-" and agent_id.startswith("agt_")
        assert codigo in pendente["mensagem"]
        # Pendente: o pedido aparece em Máquinas com o mesmo código.
        assert _pedido(gestor, codigo)["status"] == "pendente"

        _aprovar(gestor, nucleo, pendente)
        conectado = nucleo.esperar("conectado", timeout=60)
        assert conectado["agent_id"] == agent_id and conectado["machine_id"]
        primeira_instancia = conectado["instancia"]
        esperar(lambda: nucleo.status().get("ultimo_sinal"), 30, lambda: f"sem sinal de vida: {nucleo.status()}")
        esperar(lambda: nucleo.status().get("mensagens_na_fila") == 0, 30, lambda: f"fila não esvaziou: {nucleo.status()}")

        # O Portal vê o Agent, a máquina, a versão e as capacidades que ele mandou.
        agente = gestor.get(f"/api/v1/agents/{agent_id}").json()
        assert json.dumps(agente).count(conectado["machine_id"]) >= 1
        capacidades = gestor.get(f"/api/v1/agents/{agent_id}/capabilities").json()
        assert "agent.core" in json.dumps(capacidades) and "agent.execution" in json.dumps(capacidades)

        # Parado e iniciado de novo: mesma identidade, sem cadastro novo, outra instância.
        assert nucleo.parar() == 0
        assert nucleo.status()["situacao"] == "parado"
        pedidos_antes = sum(1 for e in nucleo.eventos_do_log() if e["evento"] == "cadastro.pendente")
        nucleo = Nucleo(nucleo_exe, portal_real, tmp_path / "maquina", nome, ip, "--identidade", "software")
        de_novo = nucleo.esperar("conectado", timeout=60)
        assert de_novo["agent_id"] == agent_id and de_novo["codigo_de_conferencia"] == codigo
        assert de_novo["instancia"] != primeira_instancia
        assert sum(1 for e in nucleo.eventos_do_log() if e["evento"] == "cadastro.pendente") == pedidos_antes == 1

        # Revogado no Portal: a conexão cai na hora e o Agent fica "revogado" (sem tentar à toa).
        inicio = time.monotonic()
        assert gestor.post(f"/api/v1/agents/{agent_id}/revogar", json={"motivo": "teste da fase 3"}).status_code == 200
        revogado = nucleo.esperar("revogado", timeout=20)
        print(f"\nrevogado em {time.monotonic() - inicio:.1f}s: {revogado['mensagem']}")
        nucleo.conferir_contrato()
    finally:
        nucleo.parar()


def test_clone_da_identidade_fraca_vai_para_quarentena(portal_real, gestor, nucleo_exe, tmp_path) -> None:
    nome = _nome()
    original = Nucleo(nucleo_exe, portal_real, tmp_path / "original", nome, ip_de_maquina(), "--identidade", "software",
                      "--espera-depois-de-substituida", "2")
    clone: Nucleo | None = None
    try:
        _aprovar(gestor, original, original.esperar("pendente"))
        agent_id = original.esperar("conectado", timeout=60)["agent_id"]
        assert original.parar() == 0

        # O disco copiado para outra máquina: a mesma pasta de dados (a chave em software vai junto).
        shutil.copytree(tmp_path / "original", tmp_path / "clone")
        original = Nucleo(nucleo_exe, portal_real, tmp_path / "original", nome, ip_de_maquina(), "--identidade", "software",
                          "--espera-depois-de-substituida", "2")
        original.esperar("conectado", timeout=60)
        clone = Nucleo(nucleo_exe, portal_real, tmp_path / "clone", nome, ip_de_maquina(), "--identidade", "software",
                       "--espera-depois-de-substituida", "2")

        # Uma derruba a outra (4000); a derrubada volta com a mesma instância e o Portal vê a identidade duplicada.
        original.esperar("quarentena", timeout=60)
        clone.esperar("quarentena", timeout=60)
        agente = gestor.get(f"/api/v1/agents/{agent_id}").json()
        assert "quarenten" in json.dumps(agente, ensure_ascii=False).lower()
        original.conferir_contrato()
        clone.conferir_contrato()
    finally:
        original.parar()
        if clone is not None:
            clone.parar()


@pytest.fixture(scope="session")
def vigia_exe(tmp_path_factory) -> Path:
    """Compila o vigia (o serviço) uma vez para a sessão de testes."""
    saida = tmp_path_factory.mktemp("vigia_dotnet")
    projeto = REPOSITORIO / "agent" / "src" / "Biason.Agent.Service" / "Biason.Agent.Service.csproj"
    resultado = subprocess.run(["dotnet", "build", str(projeto), "-c", "Debug", "-warnaserror", "-nologo", "-o", str(saida)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert resultado.returncode == 0, resultado.stdout[-4000:] + resultado.stderr[-2000:]
    return saida / "PortalBiason.Servico.exe"


def _pid_do_nucleo(pasta: Path) -> int | None:
    """O núcleo marca ``estado\\vivo`` com o PID dele a cada 15 s."""
    try:
        return int((pasta / "estado" / "vivo").read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _vivo(pid: int) -> bool:
    saida = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=30)
    return str(pid) in saida.stdout


def test_vigia_sobe_o_nucleo_de_novo_quando_ele_morre_e_o_leva_junto(portal_real, gestor, nucleo_exe, vigia_exe, tmp_path) -> None:
    pasta, nome = tmp_path / "maquina", _nome()
    comando = [str(vigia_exe), "--console", "--nucleo", str(nucleo_exe), "--portal", portal_real.url, "--ca", portal_real.ca,
               "--dados", str(pasta), "--nome", nome, "--x-forwarded-for", ip_de_maquina(), "--identidade", "software"]
    vigia = subprocess.Popen(comando, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    leitor = Nucleo.__new__(Nucleo)  # só para ler o status e o log da pasta
    leitor.pasta, leitor.nome, leitor.processo = pasta, nome, vigia
    try:
        _aprovar(gestor, leitor, leitor.esperar("pendente"))
        primeira = leitor.esperar("conectado", timeout=60)["instancia"]
        pid = esperar(lambda: _pid_do_nucleo(pasta), 30, lambda: "o núcleo não marcou estado/vivo")

        # Processo do núcleo morto: o vigia sobe outro (instância nova), que conecta sozinho.
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=30)
        inicio = time.monotonic()
        esperar(lambda: leitor.status().get("situacao") == "conectado" and leitor.status().get("instancia") != primeira, 60,
                lambda: f"o vigia não subiu o núcleo de novo: {leitor.status()}")
        print(f"\nnúcleo morto voltou conectado em {time.monotonic() - inicio:.1f}s")
        novo_pid = esperar(lambda: (p := _pid_do_nucleo(pasta)) != pid and p, 30, lambda: "sem PID novo")

        # Parar o vigia (como o Windows para o serviço): o núcleo para direito e fica "parado".
        vigia.stdin.close()
        assert vigia.wait(timeout=40) == 0
        assert leitor.status()["situacao"] == "parado"
        assert not _vivo(novo_pid)
        leitor.conferir_contrato()
        vigias = [json.loads(linha)["evento"] for arquivo in (pasta / "logs").glob("vigia-*.jsonl")
                  for linha in arquivo.read_text(encoding="utf-8").splitlines() if linha.strip()]
        assert "vigia.nucleo_caiu" in vigias and "vigia.parado" in vigias

        # Vigia morto de repente: o Job Object leva o núcleo junto (nunca sobram dois núcleos).
        vigia = subprocess.Popen(comando, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        leitor.esperar("conectado", timeout=60)
        pid = esperar(lambda: (p := _pid_do_nucleo(pasta)) != novo_pid and p, 30, lambda: "sem PID do terceiro núcleo")
        vigia.kill()
        vigia.wait(timeout=10)
        esperar(lambda: not _vivo(pid), 15, lambda: f"o núcleo {pid} sobreviveu ao vigia")
    finally:
        if vigia.poll() is None:
            vigia.kill()
            vigia.wait(timeout=10)


def _tem_tpm() -> bool:
    script = ("$p=New-Object System.Security.Cryptography.CngKeyCreationParameters;"
              "$p.Provider=New-Object System.Security.Cryptography.CngProvider('Microsoft Platform Crypto Provider');"
              "try{[System.Security.Cryptography.CngKey]::Create([System.Security.Cryptography.CngAlgorithm]::ECDsaP256,$null,$p).Dispose();'sim'}catch{'nao'}")
    saida = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
    return saida.stdout.strip() == "sim"


def test_identidade_no_tpm_sobrevive_ao_reinicio_e_a_desinstalacao_apaga(portal_real, nucleo_exe, tmp_path) -> None:
    if not _tem_tpm():
        pytest.skip("esta máquina não tem TPM utilizável")
    pasta, nome, ip = tmp_path / "maquina", _nome(), ip_de_maquina()
    nucleo = Nucleo(nucleo_exe, portal_real, pasta, nome, ip)
    try:
        primeiro = nucleo.esperar("pendente")
        assert primeiro["identidade"] == "forte"
        identidade = json.loads((pasta / "estado" / "identidade.json").read_text(encoding="utf-8"))
        assert identidade["chave"]["tipo"] == "tpm" and not (pasta / "estado" / "chave-software.bin").exists()
        assert nucleo.parar() == 0

        nucleo = Nucleo(nucleo_exe, portal_real, pasta, nome, ip)
        segundo = nucleo.esperar("pendente")
        assert (segundo["codigo_de_conferencia"], segundo["agent_id"]) == (primeiro["codigo_de_conferencia"], primeiro["agent_id"])
        assert nucleo.parar() == 0
    finally:
        nucleo.parar()
        apagar = subprocess.run([str(nucleo_exe), "--apagar-identidade", "--dados", str(pasta)], capture_output=True, text=True,
                                timeout=60)
        print(f"\n{apagar.stdout.strip()}")
    assert "apagada" in apagar.stdout
    de_novo = subprocess.run([str(nucleo_exe), "--apagar-identidade", "--dados", str(pasta)], capture_output=True, text=True,
                             timeout=60)
    assert "nenhuma chave" in de_novo.stdout
