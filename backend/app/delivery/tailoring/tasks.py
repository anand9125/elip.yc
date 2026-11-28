"""The drafting task. Imported by ``app.delivery.tasks`` so the worker registers it."""

from __future__ import annotations

import uuid

from app.core.queue import DEFAULT_RETRY, queue_app
from app.delivery.tailoring import drafts


@queue_app.task(name="delivery.tailor_resume", queue="default", retry=DEFAULT_RETRY)
async def tailor_resume(tailored_resume_id: str) -> None:
    """Draft the edits for one tailored resume. Idempotent (see ``drafts.run_draft``)."""
    await drafts.run_draft(uuid.UUID(tailored_resume_id))
