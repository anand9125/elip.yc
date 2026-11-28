from __future__ import annotations

import io

import docx
import pytest
from reportlab.pdfgen import canvas

from app.people.extract import (
    MAX_RESUME_BYTES,
    ResumeFormat,
    ResumeTooLargeError,
    ResumeUnreadableError,
    UnsupportedResumeTypeError,
    clean_text,
    extract_resume,
)
from tests.people.helpers import SLUGS, expected, resume_bytes


def blank_pdf() -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.rect(50, 50, 200, 200, fill=1)  # an image-like page with no text layer
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@pytest.mark.parametrize("slug", SLUGS)
def test_every_fixture_resume_has_its_facts_in_the_text(slug: str) -> None:
    data, name = resume_bytes(slug)
    result = extract_resume(data, name)
    assert result.format is (ResumeFormat.PDF if name.endswith(".pdf") else ResumeFormat.DOCX)
    want = expected(slug)
    for exp in want.experiences:
        assert exp.company in result.text
    for skill in want.skills:
        assert skill.name.lower() in result.text.lower()


def test_docx_tables_are_read() -> None:
    data, name = resume_bytes("chidi-okafor")
    text = extract_resume(data, name).text
    # Chidi's competencies live in a table.
    assert "Customer onboarding" in text or "|" in text


def test_scanned_pdf_gets_a_clear_error() -> None:
    with pytest.raises(ResumeUnreadableError) as caught:
        extract_resume(blank_pdf(), "scan.pdf")
    assert caught.value.code == "resume_has_no_text"
    assert caught.value.status_code == 422


def test_empty_docx_gets_a_clear_error() -> None:
    buffer = io.BytesIO()
    docx.Document().save(buffer)
    with pytest.raises(ResumeUnreadableError):
        extract_resume(buffer.getvalue(), "empty.docx")


def test_type_is_decided_by_content_not_name() -> None:
    with pytest.raises(UnsupportedResumeTypeError):
        extract_resume(b"hello, this is plain text" * 50, "resume.pdf")
    with pytest.raises(UnsupportedResumeTypeError) as caught:
        extract_resume(b"\xd0\xcf\x11\xe0" + b"0" * 100, "resume.doc")
    assert ".docx" in caught.value.message


def test_size_limit() -> None:
    with pytest.raises(ResumeTooLargeError):
        extract_resume(b"%PDF-" + b"0" * MAX_RESUME_BYTES, "big.pdf")


def test_corrupt_pdf() -> None:
    with pytest.raises(Exception) as caught:
        extract_resume(b"%PDF-1.7 garbage" * 10, "broken.pdf")
    assert getattr(caught.value, "code", "") == "resume_corrupt"


def test_clean_text_strips_bullets_and_spaces() -> None:
    assert clean_text("  Led   the team\r\n\n\n\n• Built it") == "Led the team\n\nBuilt it"
