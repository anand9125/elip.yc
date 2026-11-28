"""The public interface of resume tailoring.

Other modules (the agent, P2-S6) call these functions and nothing else in
this subpackage. Every function takes the caller's session and never
commits. Ownership is the caller's job: the HTTP routes check it.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.queue import enqueue
from app.delivery.tailoring import drafts
from app.delivery.tailoring.schemas import (
    ApplicationSummary,
    ApplicationView,
    TailoredResumeSummary,
    TailoredResumeView,
)
from app.delivery.tailoring.tasks import tailor_resume


async def create_draft(
    session: AsyncSession, *, profile_id: uuid.UUID, job_id: uuid.UUID
) -> TailoredResumeView:
    """Start a tailored draft of the person's resume for one job.

    Replaces any undecided draft for the same (profile, job). Returns at once
    with ``draft_status="pending"``; the edits are written by the
    ``delivery.tailor_resume`` task, which is enqueued in the caller's
    transaction. Poll :func:`get` until ``draft_status`` is ``done`` or
    ``failed``. Raises ``NotFoundError`` for an unknown profile or job.
    """
    row = await drafts.create_row(session, profile_id=profile_id, job_id=job_id)
    await enqueue(session, tailor_resume, tailored_resume_id=str(row.id))
    return drafts.to_view(row)


async def get(session: AsyncSession, tailored_resume_id: uuid.UUID) -> TailoredResumeView:
    """One tailored resume. Raises ``NotFoundError`` when there is none."""
    return drafts.to_view(await drafts.get_row(session, tailored_resume_id))


async def decide_edit(
    session: AsyncSession, tailored_resume_id: uuid.UUID, edit_index: int, accept: bool
) -> TailoredResumeView:
    """Accept or reject one edit (by its index in ``edits``); a later call overrides.

    Raises ``ConflictError`` when the draft is approved, rejected or not
    drafted yet, ``NotFoundError`` for a bad index.
    """
    return drafts.to_view(await drafts.decide_edit(session, tailored_resume_id, edit_index, accept))


async def approve(session: AsyncSession, tailored_resume_id: uuid.UUID) -> TailoredResumeView:
    """Build the final resume from the accepted edits only and store it as a PDF.

    Undecided edits are recorded as rejected. Sets ``file_key``. After this
    the draft cannot change. Raises ``ConflictError`` if already decided.
    """
    return drafts.to_view(await drafts.approve(session, tailored_resume_id))


async def reject(session: AsyncSession, tailored_resume_id: uuid.UUID) -> TailoredResumeView:
    """Discard the whole draft. After this it cannot change."""
    return drafts.to_view(await drafts.reject(session, tailored_resume_id))


async def get_file(session: AsyncSession, tailored_resume_id: uuid.UUID) -> bytes:
    """The approved resume's PDF bytes. ``NotFoundError`` before approval."""
    return await drafts.read_file(session, tailored_resume_id)


async def record_application(
    session: AsyncSession, tailored_resume_id: uuid.UUID
) -> ApplicationView:
    """Record an application for the draft's (profile, job) with the approved resume.

    Hosted job: ``submitted`` on the ``hosted`` channel. Public job: applied
    externally (channel ``external``), with the posting link. One per pair;
    a repeat returns the existing one with ``created=False``.
    """
    return await drafts.record_application(session, tailored_resume_id)


async def list_for_profile(
    session: AsyncSession, profile_id: uuid.UUID
) -> list[TailoredResumeSummary]:
    """The profile's tailored resumes, newest first, with the job named and applied marked."""
    return await drafts.list_for_profile(session, profile_id)


async def list_applications(
    session: AsyncSession, profile_id: uuid.UUID
) -> list[ApplicationSummary]:
    """The profile's applications, newest first, with the job named."""
    return await drafts.list_applications(session, profile_id)
