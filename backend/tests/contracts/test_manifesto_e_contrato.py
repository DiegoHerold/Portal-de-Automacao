"""O Portal e o contrato concordam sobre o ``automation.yaml`` (contrato oficial 1.1, 09/12/2026).

Os exemplos de ``contracts/examples/*/documents/automation-manifest--*.json`` são a referência: o que o contrato aceita
o Portal importa, e o que o contrato recusa o Portal também recusa. O validador do SDK (``portal-automacoes validar``)
usa o mesmo schema; o teste dele confere a cópia.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from modules.catalog.domain.manifest import parse_automation_manifest
from modules.shared.infrastructure.contracts import CONTRACTS_ROOT

EXEMPLOS = CONTRACTS_ROOT / "examples"
RAIZ = CONTRACTS_ROOT.parent


def _exemplos(situacao: str) -> list[Path]:
    return sorted((EXEMPLOS / situacao / "documents").glob("automation-manifest--*.json"))


def _texto(documento: dict) -> str:
    return yaml.safe_dump(documento, allow_unicode=True, sort_keys=False)


@pytest.mark.parametrize("caminho", _exemplos("valid"), ids=lambda p: p.stem)
def test_o_portal_aceita_o_que_o_contrato_aceita(caminho: Path) -> None:
    manifesto, resultado = parse_automation_manifest(_texto(json.loads(caminho.read_text(encoding="utf-8"))["documento"]))

    assert manifesto is not None, resultado.to_payload()


@pytest.mark.parametrize("caminho", _exemplos("invalid"), ids=lambda p: p.stem)
def test_o_portal_recusa_o_que_o_contrato_recusa(caminho: Path) -> None:
    manifesto, resultado = parse_automation_manifest(_texto(json.loads(caminho.read_text(encoding="utf-8"))["documento"]))

    assert manifesto is None
    assert resultado.issues


def test_ha_exemplos_dos_dois_lados() -> None:
    assert len(_exemplos("valid")) >= 3 and len(_exemplos("invalid")) >= 5


def test_os_manifestos_do_projeto_seguem_o_contrato() -> None:
    """Os ``automation.yaml`` do repositório (eco do Agent e exemplos de teste) importam sem erro."""
    arquivos = sorted((RAIZ / "agent").rglob("automation.yaml"))

    assert arquivos
    for arquivo in arquivos:
        manifesto, resultado = parse_automation_manifest(arquivo.read_text(encoding="utf-8"))
        assert manifesto is not None, (arquivo, resultado.to_payload())


def test_versao_ja_guardada_e_relida_mesmo_fora_do_contrato() -> None:
    """O contrato vale para o que entra: uma versão antiga (aqui, executável sem path) continua legível."""
    antigo = json.dumps({"schema_version": "1.0", "automation": {"id": "antiga.exe", "name": "Antiga", "version": "1.0.0"},
                         "runtime": {"id": "nativo", "version": "1"}, "entrypoint": {"type": "executable"},
                         "execution": {"mode": "tela"}, "itens": {"nome": "Empresa", "chave": "codigo"}})
    assert parse_automation_manifest(antigo)[0] is None
    lido, resultado = parse_automation_manifest(antigo, conferir_contrato=False)
    assert lido is not None and resultado.is_valid and lido.items is not None
