"""Resume files in, plain text out. PDF and DOCX only.

The checks here run at upload time, before anything is stored, so a scanned
PDF or an empty document gets a clear error instead of an empty profile.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from enum import StrEnum

from app.core.errors import AppError, BadRequestError

MAX_RESUME_BYTES = 5 * 1024 * 1024
MAX_PDF_PAGES = 20
# Fewer letters than this and the file is treated as having no text layer.
MIN_TEXT_LETTERS = 200

PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class ResumeFormat(StrEnum):
    PDF = "pdf"
    DOCX = "docx"


CONTENT_TYPES = {ResumeFormat.PDF: PDF_TYPE, ResumeFormat.DOCX: DOCX_TYPE}


class ResumeTooLargeError(AppError):
    status_code = 413
    code = "resume_too_large"
    default_message = "The resume is larger than 5 MB."


class UnsupportedResumeTypeError(AppError):
    status_code = 415
    code = "unsupported_resume_type"
    default_message = "Upload the resume as a PDF or a Word (.docx) file."


class ResumeUnreadableError(AppError):
    """The file opened but holds no usable text (a scan, an image, or empty)."""

    status_code = 422
    code = "resume_has_no_text"
    default_message = (
        "We could not read any text in this resume. It may be a scan or an image. "
        "Upload a PDF or Word file with selectable text."
    )


@dataclass(frozen=True)
class ExtractedResume:
    format: ResumeFormat
    content_type: str
    text: str
    pages: int | None = None


def detect_format(data: bytes, file_name: str | None) -> ResumeFormat:
    """Decide by the file's bytes, not its name or the declared content type."""
    if data.startswith(b"%PDF-"):
        return ResumeFormat.PDF
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" in archive.namelist():
                    return ResumeFormat.DOCX
        except zipfile.BadZipFile:
            pass
    name = (file_name or "").lower()
    if name.endswith(".doc"):
        raise UnsupportedResumeTypeError(
            "Old Word (.doc) files are not supported. Save it as .docx or PDF."
        )
    raise UnsupportedResumeTypeError()


_BULLETS = re.compile(r"^[ \t•●▪◦‣⁃\-\*·•]+", re.M)
_SPACES = re.compile(r"[ \t ]+")
_BLANKS = re.compile(r"\n{3,}")


def clean_text(text: str) -> str:
    """Normalise whitespace and strip bullet glyphs; keep the line structure."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = _BULLETS.sub("", text)
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANKS.sub("\n\n", "\n".join(lines)).strip()


def _pdf_text(data: bytes) -> tuple[str, int]:
    import pypdf

    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise BadRequestError(
                    "This PDF is password protected.", code="resume_encrypted"
                ) from exc
        pages = reader.pages
        if len(pages) > MAX_PDF_PAGES:
            raise BadRequestError(
                f"The resume has more than {MAX_PDF_PAGES} pages.", code="resume_too_long"
            )
        return "\n".join(page.extract_text() or "" for page in pages), len(pages)
    except AppError:
        raise
    except Exception as exc:
        raise BadRequestError("This PDF could not be opened.", code="resume_corrupt") from exc


# L3: a 5 MB DOCX can unpack to gigabytes (a zip bomb). python-docx reads the
# parts whole, so the archive is checked before it is opened.
MAX_DOCX_UNPACKED_BYTES = 50 * 1024 * 1024
MAX_DOCX_ENTRIES = 2000


def check_docx_archive(data: bytes) -> None:
    """Refuse an archive with too many parts or too much unpacked data."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise BadRequestError("This Word file could not be opened.", code="resume_corrupt") from exc
    if len(infos) > MAX_DOCX_ENTRIES or sum(i.file_size for i in infos) > MAX_DOCX_UNPACKED_BYTES:
        raise BadRequestError("This Word file is too large inside.", code="resume_too_large_inside")


def _docx_text(data: bytes) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    check_docx_archive(data)
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise BadRequestError("This Word file could not be opened.", code="resume_corrupt") from exc

    lines: list[str] = []

    def walk_table(table: Table) -> None:
        for row in table.rows:
            seen: set[int] = set()
            cells: list[str] = []
            for cell in row.cells:
                # Merged cells repeat the same object across the row.
                if id(cell._tc) in seen:
                    continue
                seen.add(id(cell._tc))
                cells.append(cell.text.strip())
            line = " | ".join(cell for cell in cells if cell)
            if line:
                lines.append(line)

    # Body order: paragraphs and tables interleaved as they appear.
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            lines.append(block.text)
        elif isinstance(block, Table):
            walk_table(block)
    for section in document.sections:
        for paragraph in section.header.paragraphs:
            if paragraph.text.strip():
                lines.insert(0, paragraph.text)
    return "\n".join(lines)


def extract_resume(data: bytes, file_name: str | None = None) -> ExtractedResume:
    """Check the size and type, then pull the text out.

    Raises ``ResumeTooLargeError`` (413), ``UnsupportedResumeTypeError`` (415),
    ``BadRequestError`` for a corrupt or locked file, and
    ``ResumeUnreadableError`` (422) when there is no usable text.
    """
    if len(data) > MAX_RESUME_BYTES:
        raise ResumeTooLargeError()
    if not data:
        raise ResumeUnreadableError("The file is empty.")
    fmt = detect_format(data, file_name)
    pages: int | None = None
    if fmt is ResumeFormat.PDF:
        raw, pages = _pdf_text(data)
    else:
        raw = _docx_text(data)
    text = clean_text(raw)
    letters = sum(ch.isalpha() for ch in text)
    if letters < MIN_TEXT_LETTERS:
        raise ResumeUnreadableError(details={"letters_found": letters})
    return ExtractedResume(format=fmt, content_type=CONTENT_TYPES[fmt], text=text, pages=pages)
