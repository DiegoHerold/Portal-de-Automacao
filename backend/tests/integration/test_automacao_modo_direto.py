"""A automação de exemplo no modo direto: Portal simulado em HTTPS com CA própria + SDK.

Cada evento passa pelo validador real do Portal (Telemetry), como no gateway.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

RAIZ = Path(__file__).resolve().parents[3]
SDK = RAIZ / "sdk" / "python"
if str(SDK) not in sys.path:
    sys.path.insert(0, str(SDK))

from modules.telemetry.infrastructure.adapters.payload_validation import DefaultEventPayloadValidator  # noqa: E402
from simuladores import certificados  # noqa: E402
from simuladores.portal_simulado import PortalSimulado  # noqa: E402

EXEMPLO = SDK / "simuladores" / "automacao_exemplo.py"


def _validar_no_portal(evento: dict[str, Any]) -> dict[str, Any]:
    gravado, _, _ = DefaultEventPayloadValidator().validate("automation.event", evento)
    return gravado


@pytest.fixture(scope="module")
def pacote(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Pacote da automação com o SDK junto, como uma automação real distribuiria."""
    destino = tmp_path_factory.mktemp("pacote")
    shutil.copytree(SDK / "portal_automacoes", destino / "portal_automacoes", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(EXEMPLO, destino / EXEMPLO.name)
    return destino


@pytest.fixture(scope="module")
def modo_direto(pacote: Path, tmp_path_factory: pytest.TempPathFactory):
    pasta = tmp_path_factory.mktemp("direto")
    ca, cert, chave = certificados.gerar(pasta / "tls")
    with PortalSimulado(cert, chave, _validar_no_portal) as portal:
        portal.criar_job("job_direto_1", "token-do-job-direto")
        ambiente = {**os.environ, "PYTHONPATH": str(pacote), "PORTAL_MODO": "direto", "PORTAL_URL": portal.url,
                    "PORTAL_JOB_ID": "job_direto_1", "PORTAL_JOB_TOKEN": "token-do-job-direto",
                    "PORTAL_CA_ARQUIVO": str(ca), "PORTAL_FILA_DIR": str(pasta / "fila")}
        processo = subprocess.run([sys.executable, "-m", "automacao_exemplo"], env=ambiente, cwd=pasta,
                                  capture_output=True, text=True, timeout=120, check=False)
        assert processo.returncode == 0, processo.stderr
        job = portal.jobs["job_direto_1"]
        return processo, [_validar_no_portal(e) for e in job.eventos], job


def test_modo_direto_entrega_eventos_e_imagens_por_https(modo_direto) -> None:
    processo, gravados, job = modo_direto
    assert job.recusados == []
    ids = [e["payload"]["imagem_id"] for e in gravados if e["type"] == "passo" and "imagem_id" in e["payload"]]
    assert ids and set(ids) == set(job.imagens)
    assert "pendentes=0 recusados=0" in processo.stderr
    print(f"\nmodo direto: {len(gravados)} eventos e {len(job.imagens)} imagens por HTTPS")


def test_segredo_no_log_e_removido_antes_de_gravar(modo_direto) -> None:
    textos = [e["payload"]["texto"] for e in modo_direto[1] if e["type"] == "log"]
    assert any("senha=***" in t for t in textos)
    assert not any("NaoDeveAparecer" in t for t in textos)
