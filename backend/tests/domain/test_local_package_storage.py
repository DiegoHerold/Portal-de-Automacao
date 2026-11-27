from pathlib import Path

import pytest

from infrastructure.config import get_settings
from infrastructure.storage.local_storage import LocalPackageStorage
from modules.access.infrastructure.authentication import JwtTokenIssuer


@pytest.fixture(autouse=True)
def _local_storage_root(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_STORAGE_PATH", str(tmp_path / "packages"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_put_and_exists(tmp_path: Path):
    storage = LocalPackageStorage()
    src = tmp_path / "package.zip"
    src.write_bytes(b"fake-zip-bytes")

    stored = storage.put("automations", "dominio.atualizar/1.0.0/package.zip", src)

    assert stored.bucket == "automations"
    assert stored.size == len(b"fake-zip-bytes")
    assert storage.exists("automations", "dominio.atualizar/1.0.0/package.zip")
    assert storage.open_local_path("automations", "dominio.atualizar/1.0.0/package.zip").read_bytes() == b"fake-zip-bytes"


def test_armazenamento_local_nao_da_url_com_token(tmp_path: Path):
    """Sem URL com token na query: o Portal serve o arquivo pela rota autenticada de quem pede."""
    storage = LocalPackageStorage()
    src = tmp_path / "package.zip"
    src.write_bytes(b"x")
    storage.put("automations", "k/1.0.0/package.zip", src)

    with pytest.raises(NotImplementedError):
        storage.get_download_url("automations", "k/1.0.0/package.zip", expires_in_seconds=60)
    assert not hasattr(JwtTokenIssuer(), "create_package_download_token")


def test_delete_removes_object(tmp_path: Path):
    storage = LocalPackageStorage()
    src = tmp_path / "package.zip"
    src.write_bytes(b"x")
    storage.put("b", "k.zip", src)
    assert storage.exists("b", "k.zip")
    storage.delete("b", "k.zip")
    assert not storage.exists("b", "k.zip")
