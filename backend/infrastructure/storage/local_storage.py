from __future__ import annotations

import shutil
from pathlib import Path

from infrastructure.config import get_settings
from infrastructure.storage.base import PackageStorage, StoredObject


class LocalPackageStorage(PackageStorage):
    def __init__(self) -> None:
        self.settings = get_settings()
        self.root = Path(self.settings.local_storage_path)

    def _path_for(self, bucket: str, object_key: str) -> Path:
        return self.root / bucket / object_key

    def put(self, bucket: str, object_key: str, file_path: Path, content_type: str = "application/zip") -> StoredObject:
        target = self._path_for(bucket, object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file_path, target)
        return StoredObject(bucket=bucket, object_key=object_key, size=target.stat().st_size, content_type=content_type)

    def get_download_url(self, bucket: str, object_key: str, expires_in_seconds: int = 300) -> str:
        """Armazenamento local não tem URL própria: o Portal serve o arquivo pela rota autenticada de
        quem pede (o pacote, em ``/agent-gateway/attempts/{id}/package``; o artefato, em
        ``/artifacts/{id}/download``). Nenhum token vai na URL."""
        raise NotImplementedError("armazenamento local: o Portal serve o arquivo pela rota autenticada")

    def exists(self, bucket: str, object_key: str) -> bool:
        return self._path_for(bucket, object_key).is_file()

    def delete(self, bucket: str, object_key: str) -> None:
        path = self._path_for(bucket, object_key)
        if path.is_file():
            path.unlink()

    def open_local_path(self, bucket: str, object_key: str) -> Path:
        return self._path_for(bucket, object_key)

