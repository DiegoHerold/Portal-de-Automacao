"""Fase 4 do Agent novo: o Portal Biason se atualiza sozinho, de ponta a ponta.

O vigia e o núcleo .NET de verdade (``agent/src``) contra um Portal de verdade (``tests/db/portal_real.py``). O núcleo
é publicado em versões de teste: ``0.8.0`` faz o papel do que veio no instalador; ``0.9.1`` é a versão nova; ``0.9.2``
é a 0.9.1 com o ``PortalBiason.Nucleo.dll`` estragado (cai ao subir). As versões são assinadas pela ferramenta de
publicação deste PC (``tools/publicacao``) com a chave ``agent`` de teste e vão para a pasta de versões do Portal da
suíte (``AGENT_VERSOES_DIR``); o vigia e o núcleo recebem a raiz de teste (``--raiz``), como o instalador põe a de
verdade em ``confianca\\raiz.pem``.

1. A máquina no anel piloto vai sozinha da 0.8.0 para a 0.9.1 (baixa, confere, prepara, o vigia troca, observa e
   confirma); a 0.9.2 quebrada cai na observação, o vigia volta para a 0.9.1, a máquina conta e o Portal pausa a 0.9.2
   (o piloto volta para a 0.9.1); uma versão assinada pela chave errada fica recusada no Portal e não vai a máquina.
2. Processo morto em cada passo da troca (falha injetada com ``--falhar-em``: baixado, extraído, movido, pedido e,
   no vigia, ponteiro): a máquina sempre chega à 0.9.1, sem pasta parcial nem download sobrando.

Rodar só este arquivo (em ``backend/``)::

    .venv\\Scripts\\python.exe -m pytest -q -p no:cacheprovider -W ignore tests/db/test_agent_atualizacao.py -s
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from tests.db.confianca_de_teste import AGENT, CONTEUDO, garantir_declaracao
from tests.db.portal_real import ip_de_maquina
from tests.db.test_agent_cadastro import _limite_de_agents_folgado  # noqa: F401 - fixture autouse
from tests.db.test_agent_dotnet import Nucleo, _aprovar, _nome, esperar, gestor, vigia_exe  # noqa: F401 - fixtures

pytestmark = pytest.mark.skipif(sys.platform != "win32" or shutil.which("dotnet") is None,
                                reason="o Agent .NET é só para Windows e precisa do SDK do .NET")

REPOSITORIO = Path(__file__).resolve().parents[3]
PROJETO = REPOSITORIO / "agent" / "src" / "Biason.Agent.Core" / "Biason.Agent.Core.csproj"
for _pasta in ("publicacao", "raiz"):
    if str(REPOSITORIO / "tools" / _pasta) not in sys.path:
        sys.path.insert(0, str(REPOSITORIO / "tools" / _pasta))

import publicacao  # noqa: E402


@pytest.fixture(scope="session")
def nucleos(tmp_path_factory) -> dict[str, Path]:
    """O núcleo publicado em 0.8.0 (o "do instalador") e 0.9.1; a 0.9.2 é a 0.9.1 com a DLL estragada."""
    base = tmp_path_factory.mktemp("nucleos_versoes")
    pastas: dict[str, Path] = {}
    for versao in ("0.8.0", "0.9.1"):
        saida = base / versao
        resultado = subprocess.run(
            ["dotnet", "publish", str(PROJETO), "-c", "Debug", "-r", "win-x64", "--self-contained", "false",
             f"-p:Version={versao}", "-p:DebugType=none", "-nologo", "-warnaserror", "-o", str(saida)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        assert resultado.returncode == 0, resultado.stdout[-4000:] + resultado.stderr[-2000:]
        pastas[versao] = saida
    quebrada = base / "0.9.2"
    shutil.copytree(pastas["0.9.1"], quebrada)
    (quebrada / "PortalBiason.Nucleo.dll").write_bytes(b"isto nao e uma dll do Portal Biason")
    pastas["0.9.2"] = quebrada
    return pastas


@pytest.fixture
def versoes(sessao, raiz_de_teste) -> Path:
    """A pasta de versões do Portal da suíte, vazia, e o Portal sem andamento de versões nem estado desejado."""
    pasta = Path(os.environ["AGENT_VERSOES_DIR"])
    for item in pasta.iterdir():
        shutil.rmtree(item) if item.is_dir() else item.unlink()
    sessao.execute(text("DELETE FROM estados_desejados"))
    sessao.execute(text("DELETE FROM agent_versoes"))
    sessao.commit()
    garantir_declaracao(sessao)
    return pasta


def _publicar(versoes: Path, nucleo: Path, versao: str, *, chave: Any = AGENT) -> None:
    """O que o ``montar.ps1 -Publicar`` faz neste PC: ZIP + manifesto assinado em ``agent/versoes/<v>/``."""
    if not (versoes / versao).exists():
        publicacao.assinar_versao(nucleo, versao, "0.0.0", chave, versoes / versao)


def _distribuir(sessao) -> None:
    """O que a tarefa de 5 em 5 min faz (``workers.tasks.versoes_do_agent_tasks.distribuir``)."""
    from modules.fleet.infrastructure.versoes_do_agent import avisar, montar_estado_desejado

    sessao.expire_all()
    estado = montar_estado_desejado(sessao)
    estado.versoes.promover_vencidas()
    estado.atualizar()
    sessao.commit()
    avisar(estado.agents_avisar)


class Vigia:
    """O vigia em primeiro plano (como o serviço, sem o Windows): sobe o núcleo do "instalador" ou a versão apontada."""

    def __init__(self, exe: Path, nucleo: Path, portal: Any, pasta: Path, nome: str, ip: str, raiz: Path, *extras: str) -> None:
        self.comando = [str(exe), "--console", "--nucleo", str(nucleo / "PortalBiason.Nucleo.exe"), "--portal", portal.url,
                        "--ca", portal.ca, "--dados", str(pasta), "--nome", nome, "--x-forwarded-for", ip,
                        "--identidade", "software", "--raiz", str(raiz), "--conectar-em", "60", "--observar-por", "8"]
        self.leitor = Nucleo.__new__(Nucleo)  # só lê o status.json e os logs da pasta
        self.leitor.pasta, self.leitor.nome = pasta, nome
        self.subir(*extras)

    def subir(self, *extras: str) -> None:
        self.processo = subprocess.Popen([*self.comando, *extras], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
        self.leitor.processo = self.processo

    def parar(self) -> None:
        if self.processo.poll() is None:
            self.processo.stdin.close()
            try:
                self.processo.wait(timeout=40)
            except subprocess.TimeoutExpired:
                self.processo.kill()
                self.processo.wait(timeout=10)

    @property
    def pasta(self) -> Path:
        return self.leitor.pasta

    def ponteiro(self) -> dict[str, Any]:
        try:
            return json.loads((self.pasta / "estado" / "versao.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def esperar_versao(self, versao: str, timeout: float = 180) -> None:
        """A versão apontada, confirmada (fora da observação), e o núcleo dela conectado."""
        def chegou() -> bool:
            ponteiro, status = self.ponteiro(), self.leitor.status()
            return (ponteiro.get("atual") == versao and not ponteiro.get("observando_desde")
                    and status.get("versao") == versao and status.get("situacao") == "conectado")

        esperar(chegou, timeout, lambda: f"não chegou à {versao}: {self.ponteiro()} {self.leitor.status()}\n{self.log_do_vigia()}"
                                         f"\n{self.leitor.final_do_log()}")

    def log_do_vigia(self) -> str:
        linhas = [linha for arquivo in sorted((self.pasta / "logs").glob("vigia-*.jsonl"))
                  for linha in arquivo.read_text(encoding="utf-8").splitlines() if linha.strip()]
        return "\n".join(linhas[-15:])


def _maquina_no_piloto(gestor, vigia: Vigia) -> str:
    aprovado = _aprovar(gestor, vigia.leitor, vigia.leitor.esperar("pendente", timeout=60))
    machine_id = aprovado["maquina"]["id"]
    resposta = gestor.put(f"/api/v1/maquinas/{machine_id}/anel", json={"anel": "piloto"})
    assert resposta.status_code == 200, resposta.text
    return machine_id


def _linha(sessao, sql: str, **params: Any) -> Any:
    sessao.expire_all()
    return sessao.execute(text(sql), params).first()


def test_vai_sozinho_para_a_versao_nova_e_a_quebrada_volta_e_pausa_o_anel(portal_real, gestor, sessao, nucleos, vigia_exe,
                                                                          versoes, raiz_de_teste, tmp_path) -> None:
    _publicar(versoes, nucleos["0.9.1"], "0.9.1")
    vigia = Vigia(vigia_exe, nucleos["0.8.0"], portal_real, tmp_path / "maquina", _nome(), ip_de_maquina(), raiz_de_teste)
    try:
        assert vigia.leitor.esperar("pendente", timeout=60)["versao"] == "0.8.0"
        machine_id = _maquina_no_piloto(gestor, vigia)

        # De 0.8 para 0.9.1 sozinho: baixa, confere, prepara, troca, observa e confirma.
        inicio = time.monotonic()
        vigia.esperar_versao("0.9.1")
        print(f"\n0.8.0 -> 0.9.1 confirmada em {time.monotonic() - inicio:.1f}s")
        assert (vigia.pasta / "versoes" / "0.9.1" / "nucleo" / "PortalBiason.Nucleo.exe").is_file()
        esperar(lambda: _linha(sessao, "SELECT current_version FROM agents WHERE machine_id = :m AND identity_status = 'aprovada'",
                               m=machine_id) == ("0.9.1",), 30, lambda: "o Portal não viu a 0.9.1")
        esperar(lambda: (linha := _linha(sessao, "SELECT andamento FROM estados_desejados WHERE machine_id = :m", m=machine_id))
                and linha[0] and linha[0]["items"][0]["state"] == "ok" and linha[0]["items"][0]["version"] == "0.9.1",
                30, lambda: "a máquina não contou que está ok na 0.9.1")

        # A 0.9.2 quebrada cai na observação: volta para a 0.9.1 e o Portal pausa a 0.9.2.
        _publicar(versoes, nucleos["0.9.2"], "0.9.2")
        _distribuir(sessao)
        esperar(lambda: (linha := _linha(sessao, "SELECT pausada_em, motivo_da_pausa FROM agent_versoes WHERE versao = '0.9.2'"))
                and linha[0] is not None, 180,
                lambda: f"a 0.9.2 não foi pausada: {vigia.ponteiro()}\n{vigia.log_do_vigia()}\n{vigia.leitor.final_do_log()}")
        motivo = _linha(sessao, "SELECT motivo_da_pausa FROM agent_versoes WHERE versao = '0.9.2'")[0]
        assert vigia.leitor.nome in motivo and "NUCLEO_CAIU" in motivo, motivo
        ponteiro = vigia.ponteiro()
        assert ponteiro["atual"] == "0.9.1" and [r["versao"] for r in ponteiro["ruins"]] == ["0.9.2"]
        vigia.esperar_versao("0.9.1", timeout=60)
        visao = gestor.get("/api/v1/agents/versoes").json()
        assert visao["aneis"]["piloto"] == "0.9.1"
        linha = next(m for m in visao["maquinas"] if m["maquina_id"] == machine_id)
        assert linha["desejada"] == "0.9.1" and linha["atual"] == "0.9.1"

        # Assinada pela chave de conteúdo: o Portal recusa e não manda a máquina nenhuma.
        _publicar(versoes, nucleos["0.9.1"], "0.9.3", chave=CONTEUDO)
        _distribuir(sessao)
        visao = gestor.get("/api/v1/agents/versoes").json()
        recusada = next(v for v in visao["versoes"] if v["versao"] == "0.9.3")
        assert (recusada["situacao"], recusada["recusa"]) == ("recusada", "PAPEL_ERRADO")
        assert visao["aneis"]["piloto"] == "0.9.1"
        time.sleep(5)
        assert vigia.ponteiro()["atual"] == "0.9.1" and not (vigia.pasta / "versoes" / "0.9.3").exists()
        vigia.leitor.conferir_contrato()
    finally:
        vigia.parar()


def _zerar_a_troca(pasta: Path) -> None:
    """Volta a máquina ao núcleo do "instalador", mantendo a identidade, a fila e o estado desejado guardado."""
    for nome in ("versoes", "recebidos"):
        shutil.rmtree(pasta / nome, ignore_errors=True)
    for nome in ("versao.json", "proxima-versao.json", "conectou", "atualizacao.json"):
        (pasta / "estado" / nome).unlink(missing_ok=True)
    for marca in (pasta / "estado").glob("falhou-em-*"):
        marca.unlink()


def test_processo_morto_em_cada_passo_da_troca_nao_quebra(portal_real, gestor, sessao, nucleos, vigia_exe, versoes,
                                                         raiz_de_teste, tmp_path) -> None:
    _publicar(versoes, nucleos["0.9.1"], "0.9.1")
    vigia = Vigia(vigia_exe, nucleos["0.8.0"], portal_real, tmp_path / "maquina", _nome(), ip_de_maquina(), raiz_de_teste)
    try:
        _maquina_no_piloto(gestor, vigia)
        vigia.esperar_versao("0.9.1")

        for passo in ("baixado", "extraido", "movido", "pedido", "ponteiro"):
            vigia.parar()
            _zerar_a_troca(vigia.pasta)
            vigia.subir("--falhar-em", passo)
            if passo == "ponteiro":
                # Quem morre é o vigia, logo depois de gravar o ponteiro; o Windows o subiria de novo.
                esperar(lambda: vigia.processo.poll() is not None, 120,
                        lambda: f"o vigia não morreu no passo {passo}\n{vigia.log_do_vigia()}")
                vigia.subir()
            inicio = time.monotonic()
            vigia.esperar_versao("0.9.1")
            print(f"\nmorto em '{passo}': chegou à 0.9.1 em {time.monotonic() - inicio:.1f}s")
            assert (vigia.pasta / "estado" / f"falhou-em-{passo}").is_file(), f"a falha em {passo} não aconteceu"
            assert [p.name for p in (vigia.pasta / "versoes").iterdir()] == ["0.9.1"]
            assert not any((vigia.pasta / "recebidos").iterdir())
        vigia.leitor.conferir_contrato()
    finally:
        vigia.parar()
