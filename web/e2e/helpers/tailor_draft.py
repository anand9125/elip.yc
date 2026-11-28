"""E2E helper: a tailoring draft with real edits, on the e2e database.

The fake provider writes no edits, so the e2e scripts the drafting model's
reply here and runs the real task body (`drafts.run_draft`) inline: the real
grounding check, storage and API then serve the draft. Run from `backend/`:

    uv run python ../web/e2e/helpers/tailor_draft.py draft <email> <job_id>
    uv run python ../web/e2e/helpers/tailor_draft.py pdf-text <file.pdf>

Prints one JSON line.
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid

from sqlalchemy import select


async def draft(email: str, job_id: str) -> dict[str, object]:
    from app import llm
    from app.core.auth_models import User
    from app.core.db import session_scope
    from app.delivery.tailoring import drafts
    from app.delivery.tailoring.schemas import RawDraft, RawEdit
    from app.people import service as people_service

    async with session_scope() as session:
        user = await session.scalar(select(User).where(User.email == email))
        assert user is not None, f"no user {email}"
        profile = await people_service.get_profile_for_user(session, user.id)
        assert profile is not None, "no profile"
        row = await drafts.create_row(session, profile_id=profile.id, job_id=uuid.UUID(job_id))
        draft_id = row.id
        data = profile

    summary = data.summary or ""
    bullet = data.experiences[0].bullets[0]
    skills = ", ".join(s.name for s in data.skills)
    reordered = ", ".join([s.name for s in data.skills][::-1])
    reply = RawDraft(
        edits=[
            RawEdit(
                section="summary",
                before=summary,
                after=summary.replace("Backend engineer who builds", "Backend engineer building"),
                reason="Leads with what you build, which is what this team hires for.",
            ),
            RawEdit(
                section="experience",
                experience_index=0,
                bullet_index=0,
                before=bullet,
                after="Cut settlement breaks by 70 percent by rebuilding the merchant ledger in Go.",
                reason="Puts the result first.",
            ),
            RawEdit(
                section="skills",
                before=skills,
                after=reordered,
                reason="Puts the skills this job asks for first.",
            ),
            RawEdit(
                section="experience",
                experience_index=0,
                bullet_index=1,
                before=data.experiences[0].bullets[1],
                after="Led a team of 40 engineers at Stripe on payment APIs.",
                reason="Shows leadership.",
            ),
        ]
    )
    llm.fake_llm.on_structured("delivery.tailor_resume", reply)
    await drafts.run_draft(draft_id)
    return {"id": str(draft_id)}


def pdf_text(path: str) -> dict[str, object]:
    from pypdf import PdfReader

    return {"text": "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)}


def main() -> None:
    mode = sys.argv[1]
    if mode == "draft":
        out = asyncio.run(draft(sys.argv[2], sys.argv[3]))
    elif mode == "pdf-text":
        out = pdf_text(sys.argv[2])
    else:
        raise SystemExit(f"unknown mode {mode}")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
