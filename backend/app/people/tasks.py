"""Background tasks for the `people` module. Both are idempotent."""

from __future__ import annotations

import uuid

from app.core.queue import DEFAULT_RETRY, queue_app
from app.people import resumes


@queue_app.task(name="people.parse_resume", queue="default", retry=DEFAULT_RETRY)
async def parse_resume_task(resume_id: str) -> None:
    """Parse a resume and rebuild the profile from it (skipped when already parsed)."""
    await resumes.run_parse(uuid.UUID(resume_id))


@queue_app.task(name="people.embed_profile", queue="default", retry=DEFAULT_RETRY)
async def embed_profile_task(profile_id: str) -> None:
    """Re-embed a profile when its embedded text changed (otherwise a no-op)."""
    await resumes.run_embed(uuid.UUID(profile_id))
