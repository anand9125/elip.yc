"""Uploads and files (L3 area 5)."""

from __future__ import annotations

import io
import zipfile

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError
from app.core.files import LocalFileStore, normalise_key
from app.people.extract import MAX_DOCX_UNPACKED_BYTES, MAX_RESUME_BYTES, check_docx_archive
from app.people.models import Resume
from tests.security.world import as_, build_world

ME = as_("uploader@example.com")


def _docx(document_xml: bytes, extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")
        archive.writestr("word/document.xml", document_xml)
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return buf.getvalue()


async def _upload(client: httpx.AsyncClient, name: str, data: bytes, ctype: str) -> httpx.Response:
    return await client.post("/api/people/resumes", files={"file": (name, data, ctype)}, headers=ME)


async def test_type_is_decided_by_the_bytes_not_the_name(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    for name, data, ctype in (
        ("cv.pdf", b"MZ\x90\x00 an exe pretending", "application/pdf"),
        ("cv.pdf", b"<html><script>alert(1)</script></html>", "application/pdf"),
        ("cv.docx", b"PK\x03\x04 not a zip", "application/vnd.openxmlformats"),
        ("cv.svg", b"<svg onload=alert(1)>", "image/svg+xml"),
    ):
        r = await _upload(client, name, data, ctype)
        assert r.status_code in (400, 415), (name, r.status_code, r.text)
    assert await db.scalar(select(Resume)) is None


async def test_size_limit(db: AsyncSession, client: httpx.AsyncClient) -> None:
    r = await _upload(client, "cv.pdf", b"%PDF-1.4 " + b"0" * MAX_RESUME_BYTES, "application/pdf")
    assert r.status_code == 413


async def test_page_limit(db: AsyncSession, client: httpx.AsyncClient) -> None:
    import pypdf

    writer = pypdf.PdfWriter()
    for _ in range(25):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    r = await _upload(client, "cv.pdf", buf.getvalue(), "application/pdf")
    assert r.status_code == 400 and r.json()["error"]["code"] == "resume_too_long"


def test_docx_zip_bomb_is_refused_before_it_is_unpacked() -> None:
    # 60 MB of zeros compresses to about 60 KB: well under the upload limit.
    bomb = _docx(b"<w:document/>", {"word/media/zeros.bin": b"\0" * (MAX_DOCX_UNPACKED_BYTES + 10)})
    assert len(bomb) < MAX_RESUME_BYTES
    with pytest.raises(BadRequestError) as caught:
        check_docx_archive(bomb)
    assert caught.value.code == "resume_too_large_inside"
    many = _docx(b"<w:document/>", {f"x/{n}.xml": b"" for n in range(2100)})
    with pytest.raises(BadRequestError):
        check_docx_archive(many)


async def test_docx_zip_bomb_upload_is_refused(db: AsyncSession, client: httpx.AsyncClient) -> None:
    bomb = _docx(b"<w:document/>", {"word/media/zeros.bin": b"\0" * (MAX_DOCX_UNPACKED_BYTES + 10)})
    r = await _upload(client, "cv.docx", bomb, "application/octet-stream")
    assert r.status_code == 400 and r.json()["error"]["code"] == "resume_too_large_inside"


async def test_the_uploaded_name_never_becomes_a_path(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    from tests.people.helpers import SLUGS, resume_bytes

    slug = next(s for s in SLUGS if resume_bytes(s)[1].endswith(".pdf"))
    data, _ = resume_bytes(slug)
    r = await _upload(client, "../../../etc/passwd.pdf", data, "application/pdf")
    assert r.status_code == 202, r.text
    row = await db.scalar(select(Resume))
    assert row is not None
    assert ".." not in row.file_key and "passwd" not in row.file_key
    assert row.file_key.startswith("resumes/")
    assert "/" not in (row.file_name or "") and ".." not in (row.file_name or "")


@pytest.mark.parametrize(
    "key", ["../x", "/etc/passwd", "a/../../b", "a\\b", "a\x00b", "", "resumes/../../x"]
)
def test_file_store_refuses_escaping_keys(key: str, tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = LocalFileStore(tmp_path)
    with pytest.raises(BadRequestError):
        normalise_key(key)
        store._path(key)


async def test_files_are_served_as_downloads_with_safe_types(
    db: AsyncSession, client: httpx.AsyncClient
) -> None:
    """Every file route: the owner (or the company applied to) only, never an executable or
    HTML type, never sniffed, never cached by a shared cache."""
    w = await build_world(db, client)
    for path, who in (
        (f"/api/delivery/tailored-resumes/{w.id('tailored_a')}/file", w.cand_a),
        (f"/api/companies/applications/{w.id('application_a')}/resume", w.owner_a),
        (f"/api/companies/hires/{w.id('hire_a')}/invoice.pdf", w.owner_a),
        ("/api/account/export", w.cand_a),
    ):
        r = await client.get(path, headers=as_(who))
        assert r.status_code == 200, (path, r.text)
        ctype = r.headers["content-type"].split(";")[0]
        assert ctype in ("application/pdf", "application/json", "application/octet-stream"), path
        assert r.headers["x-content-type-options"] == "nosniff", path
        assert "no-store" in r.headers.get("cache-control", "") or "private" in r.headers.get(
            "cache-control", ""
        ), path
        disposition = r.headers.get("content-disposition", "")
        assert disposition.startswith(("attachment", "inline")), path
        assert "\n" not in disposition and "\r" not in disposition
        # A company that was not applied to, and another candidate, get 404
        # (the export is always the caller's own).
        if path != "/api/account/export":
            for intruder in (w.owner_b, w.cand_b):
                assert (await client.get(path, headers=as_(intruder))).status_code == 404
