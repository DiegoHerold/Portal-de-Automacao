"""Reimportar um ZIP nunca troca o pacote guardado de uma versão (diagnóstico de 09/12/2026).

Antes, a prévia gravava o pacote em ``{chave}/{versao}/package.zip`` antes de conferir se a versão já existia:
mandar de novo o ZIP de uma versão importada (ou assinada) trocava os bytes guardados, e duas prévias da mesma
versão nova dividiam o mesmo arquivo. Agora só a prévia válida e nova grava, num caminho só dela.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

from sqlalchemy import text

from tests.db.semente import automacao

IMPORTAR = "/api/v1/automations/import"


def _zip(chave: str, conteudo: str) -> bytes:
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as pacote:
        pacote.writestr("automation.yaml", json.dumps({
            "schema_version": 1, "id": chave, "name": chave, "version": "1.0.0",
            "runtime": {"id": "powershell", "version": "5.1.0"},
            "entrypoint": {"type": "powershell-script", "path": "rodar.ps1"},
            "execution": {"mode": "background"},
        }))
        pacote.writestr("rodar.ps1", f"Write-Output '{conteudo}'")
    return memoria.getvalue()


def _previa(cliente, chave: str, conteudo: str) -> dict:
    r = cliente.post(f"{IMPORTAR}/upload", files={"file": ("a.zip", _zip(chave, conteudo), "application/zip")})
    assert r.status_code == 200, r.text
    return r.json()


def _pacote_guardado(sessao, version_id: int) -> tuple[bytes, str]:
    from infrastructure.storage import get_package_storage

    sessao.expire_all()
    bucket, chave, sha = sessao.execute(text(
        "SELECT o.bucket, o.object_key, p.sha256 FROM automation_versions v"
        " JOIN automation_packages p ON p.id = v.package_id JOIN stored_objects o ON o.id = p.stored_object_id"
        " WHERE v.id = :v"), {"v": version_id}).one()
    return get_package_storage().open_local_path(bucket, chave).read_bytes(), sha


def test_reimportar_a_mesma_versao_nao_troca_o_pacote_guardado(cliente, sessao, monkeypatch) -> None:
    from modules.access.api.dependencies import get_current_user

    administrador = cliente.app.dependency_overrides[get_current_user]()
    administrador.email = "admin@portal.local"
    monkeypatch.setitem(cliente.app.dependency_overrides, get_current_user, lambda: administrador)
    _, base = automacao(sessao)
    categoria = sessao.execute(text(
        "SELECT category_id FROM automations WHERE id = (SELECT automation_id FROM automation_versions WHERE id = :v)"),
        {"v": base}).scalar_one()
    chave = f"sem-sobrescrever-{base}"

    # Duas prévias da mesma versão nova, com conteúdos diferentes: cada uma guarda o seu arquivo.
    primeira = _previa(cliente, chave, "primeira")
    segunda = _previa(cliente, chave, "segunda")
    assert primeira["validation_status"] == segunda["validation_status"] == "valid"
    assert primeira["package_sha256"] != segunda["package_sha256"]

    importada = cliente.post(f"{IMPORTAR}/{primeira['staging_id']}/confirm", json={"category_id": categoria})
    assert importada.status_code == 200, importada.text
    versao = importada.json()["id"]
    guardado, sha = _pacote_guardado(sessao, versao)
    assert sha == primeira["package_sha256"]
    assert hashlib.sha256(guardado).hexdigest() == sha  # a segunda prévia não trocou o arquivo da primeira

    # A mesma versão de novo, com outro conteúdo: avisa que já existe, não abre prévia e não grava nada.
    repetida = _previa(cliente, chave, "trocada")
    assert repetida["already_imported"] is True and repetida["staging_id"] is None
    depois, _ = _pacote_guardado(sessao, versao)
    assert depois == guardado
