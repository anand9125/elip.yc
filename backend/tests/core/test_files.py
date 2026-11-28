from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.core.errors import BadRequestError, NotFoundError
from app.core.files import FileStore, LocalFileStore, get_file_store


@pytest.fixture
def store(tmp_path: Path) -> LocalFileStore:
    return LocalFileStore(tmp_path / "files")


async def test_put_get_delete_roundtrip(store: LocalFileStore) -> None:
    data = b"%PDF-1.7 fake resume"
    stored = await store.put("resumes/abc/cv.pdf", data, content_type="application/pdf")
    assert stored.key == "resumes/abc/cv.pdf"
    assert stored.size == len(data)
    assert stored.sha256 == hashlib.sha256(data).hexdigest()
    assert stored.content_type == "application/pdf"

    assert await store.get("resumes/abc/cv.pdf") == data

    await store.delete("resumes/abc/cv.pdf")
    with pytest.raises(NotFoundError):
        await store.get("resumes/abc/cv.pdf")
    await store.delete("resumes/abc/cv.pdf")  # deleting again is not an error


async def test_put_replaces_existing(store: LocalFileStore) -> None:
    await store.put("a.txt", b"one")
    await store.put("a.txt", b"two")
    assert await store.get("a.txt") == b"two"


async def test_url_points_at_the_file(store: LocalFileStore) -> None:
    await store.put("docs/x.txt", b"hello")
    url = await store.url("docs/x.txt")
    assert url.startswith("file://")
    assert url.endswith("/docs/x.txt")
    assert await store.get("docs/x.txt") == b"hello"
    with pytest.raises(NotFoundError):
        await store.url("docs/missing.txt")


@pytest.mark.parametrize(
    "key", ["../outside.txt", "/etc/passwd", "a/../../b", "", "a\\b", "a\x00b"]
)
async def test_keys_cannot_escape_the_root(store: LocalFileStore, key: str) -> None:
    with pytest.raises(BadRequestError):
        await store.put(key, b"x")
    with pytest.raises(BadRequestError):
        await store.get(key)


def test_configured_store_satisfies_the_interface() -> None:
    store: FileStore = get_file_store()
    assert isinstance(store, LocalFileStore)
