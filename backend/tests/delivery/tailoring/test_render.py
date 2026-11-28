from __future__ import annotations

import io

import pypdf

from app.delivery.tailoring.grounding import ground_edits, norm
from app.delivery.tailoring.render import apply_edits, render_pdf
from tests.delivery.tailoring.helpers import asha, honest_draft, job


def pdf_text(data: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_only_accepted_edits_are_applied_and_the_pdf_text_matches() -> None:
    profile = asha()
    edits, _ = ground_edits(honest_draft().edits, profile=profile, resume_text="", job=job())
    edits[0].accepted = True  # summary
    edits[1].accepted = False  # bullet
    edits[2].accepted = True  # skills
    final = apply_edits(profile, edits)
    assert final.summary is not None and edits[0].after in final.summary
    assert final.experiences[0].bullets[1] == profile.experiences[0].bullets[1]
    assert [s.name for s in final.skills][:2] == ["Go", "Kubernetes"]
    assert profile.summary is not None and edits[0].after not in profile.summary  # input untouched

    data = render_pdf(final)
    assert data.startswith(b"%PDF")
    text = norm(pdf_text(data))
    assert norm(edits[0].after) in text
    assert norm(edits[0].before) not in text
    assert norm(edits[1].before) in text and norm(edits[1].after) not in text
    assert norm("Go, Kubernetes, Distributed systems") in text
    for value in ("Asha Rao", "asha.rao@example.com", "+91 90000 00101", "Northwind Payments"):
        assert norm(value) in text
    assert len(pypdf.PdfReader(io.BytesIO(data)).pages) == 1
