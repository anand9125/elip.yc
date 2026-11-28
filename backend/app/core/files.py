"""File storage behind one interface. Local disk now; S3 later, same interface."""

from __future__ import annotations

import asyncio
import hashlib
import shutil
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Protocol

from app.core.config import get_settings
from app.core.errors import BadRequestError, NotFoundError


@dataclass(frozen=True)
class StoredFile:
    key: str
    size: int
    sha256: str
    content_type: str | None


class FileStore(Protocol):
    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StoredFile:
        """Store ``data`` under ``key``, replacing anything already there."""
        ...

    async def get(self, key: str) -> bytes:
        """The bytes under ``key``. Raises :class:`NotFoundError` when missing."""
        ...

    async def delete(self, key: str) -> None:
        """Remove ``key``. Deleting a missing key is not an error."""
        ...

    async def delete_folder(self, prefix: str) -> None:
        """Remove every file under ``prefix`` and the folder. A missing folder is fine."""
        ...

    async def url(self, key: str, *, expires_in: int = 3600) -> str:
        """A URL the caller can read the file from, valid for ``expires_in`` seconds."""
        ...


def normalise_key(key: str) -> str:
    """Keys are relative POSIX paths, e.g. ``resumes/<profile id>/cv.pdf``."""
    path = PurePosixPath(key)
    if not key or path.is_absolute() or ".." in path.parts or "\\" in key or "\x00" in key:
        raise BadRequestError("Invalid file key.", details={"key": key})
    return str(path)


class LocalFileStore:
    """Files on local disk under one root directory. For development and tests."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / normalise_key(key)).resolve()
        if self.root not in path.parents:
            raise BadRequestError("Invalid file key.", details={"key": key})
        return path

    async def put(self, key: str, data: bytes, *, content_type: str | None = None) -> StoredFile:
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)

        await asyncio.to_thread(_write)
        return StoredFile(
            key=normalise_key(key),
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            content_type=content_type,
        )

    async def get(self, key: str) -> bytes:
        path = self._path(key)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError as exc:
            raise NotFoundError("File not found.", details={"key": key}) from exc

    async def delete(self, key: str) -> None:
        path = self._path(key)
        await asyncio.to_thread(path.unlink, True)

    async def delete_folder(self, prefix: str) -> None:
        path = self._path(prefix)

        def _remove() -> None:
            if path.is_dir():
                shutil.rmtree(path)

        await asyncio.to_thread(_remove)

    async def url(self, key: str, *, expires_in: int = 3600) -> str:
        path = self._path(key)
        if not path.exists():
            raise NotFoundError("File not found.", details={"key": key})
        return path.as_uri()


@lru_cache(maxsize=1)
def get_file_store() -> FileStore:
    settings = get_settings()
    return LocalFileStore(settings.file_store_dir)
