"""Stored drafts: rows, the drafting task body, decisions, the file, applications.

``service.py`` is the public face; this file holds the work. Functions that
take a session never commit, except :func:`run_draft`, which is a task body
and manages its own transactions.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    ApplicationChannel,
    ApplicationStatus,
    JobOrigin,
    JobRecord,
    JobSourceKind,
    ProfileData,
    TailoredResumeStatus,
)
from app.core.db import session_scope
from app.core.errors import ConflictError, NotFoundError
from app.core.files import get_file_store
from app.delivery.models import Application, TailoredResume
from app.delivery.tailoring import drafting
from app.delivery.tailoring.grounding import profile_text
from app.delivery.tailoring.render import apply_edits, render_pdf
from app.delivery.tailoring.schemas import (
    ApplicationSummary,
    ApplicationView,
    DraftStatus,
    DroppedEdit,
    TailoredEdit,
    TailoredResumeSummary,
    TailoredResumeView,
)
from app.jobs import service as jobs_service
from app.llm import StructuredOutputError
from app.matching import service as matching_service
from app.people import service as people_service

logger = logging.getLogger(__name__)
PDF_TYPE = "application/pdf"


# --- reading -----------------------------------------------------------------------


def to_view(row: TailoredResume) -> TailoredResumeView:
    return TailoredResumeView(
        id=row.id,
        profile_id=row.profile_id,
        job_id=row.job_id,
        status=TailoredResumeStatus(row.status),
        draft_status=DraftStatus(row.draft_status),
        draft_error=row.draft_error,
        edits=[TailoredEdit.model_validate(e) for e in row.edits or []],
        dropped_edits=[DroppedEdit.model_validate(d) for d in row.dropped_edits or []],
        prompt_version=row.prompt_version,
        file_key=row.file_key,
        decided_at=row.decided_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def get_row(
    session: AsyncSession, tailored_resume_id: uuid.UUID, *, for_update: bool = False
) -> TailoredResume:
    query = select(TailoredResume).where(TailoredResume.id == tailored_resume_id)
    if for_update:
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise NotFoundError("No such tailored resume.")
    return row


async def owned_by(
    session: AsyncSession, tailored_resume_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """True when the tailored resume belongs to the user's profile."""
    profile = await people_service.get_profile_for_user(session, user_id)
    if profile is None:
        return False
    found = await session.scalar(
        select(TailoredResume.id).where(
            TailoredResume.id == tailored_resume_id, TailoredResume.profile_id == profile.id
        )
    )
    return found is not None


# --- creating and drafting -----------------------------------------------------------


async def create_row(
    session: AsyncSession, *, profile_id: uuid.UUID, job_id: uuid.UUID
) -> TailoredResume:
    """A new pending draft, replacing any undecided draft for the same pair."""
    await people_service.get_profile(session, profile_id)  # NotFoundError if missing
    await jobs_service.get(session, job_id)
    await session.execute(
        delete(TailoredResume).where(
            TailoredResume.profile_id == profile_id,
            TailoredResume.job_id == job_id,
            TailoredResume.status == TailoredResumeStatus.DRAFT.value,
        )
    )
    primary = await _primary_resume(session, profile_id)
    row = TailoredResume(
        profile_id=profile_id,
        job_id=job_id,
        base_resume_id=primary.id if primary else None,
        edits=[],
        status=TailoredResumeStatus.DRAFT.value,
        draft_status=DraftStatus.PENDING.value,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row


async def _primary_resume(
    session: AsyncSession, profile_id: uuid.UUID
) -> people_service.PrimaryResume | None:
    return await people_service.get_primary_resume(session, profile_id)


async def _match_for(
    session: AsyncSession, profile_id: uuid.UUID, job_id: uuid.UUID
) -> tuple[list[str], list[str]]:
    """The stored match's reasons and gaps for this job, or two empty lists."""
    match = await matching_service.find_match(session, profile_id, job_id)
    return (list(match.reasons), list(match.gaps)) if match else ([], [])


async def gather_inputs(
    session: AsyncSession, profile_id: uuid.UUID, job_id: uuid.UUID
) -> tuple[ProfileData, str, JobRecord, list[str], list[str]]:
    record = await people_service.get_profile(session, profile_id)
    profile = ProfileData.model_validate(record.model_dump(include=set(ProfileData.model_fields)))
    job = await jobs_service.get(session, job_id)
    primary = await _primary_resume(session, profile_id)
    # Seeded resumes carry no extracted text; the profile itself is then the resume.
    resume_text = (primary.parsed_text if primary else None) or profile_text(profile)
    reasons, gaps = await _match_for(session, profile_id, job_id)
    return profile, resume_text, job, reasons, gaps


async def run_draft(tailored_resume_id: uuid.UUID) -> None:
    """The drafting task body. Idempotent: a finished or decided draft is left alone.

    The LLM call happens outside any transaction. A reply that stays invalid
    after the gateway's repair ends as ``failed``; a provider error re-raises
    so the queue retries.
    """
    async with session_scope() as session:
        row = await session.scalar(
            select(TailoredResume).where(TailoredResume.id == tailored_resume_id).with_for_update()
        )
        if row is None or row.status != TailoredResumeStatus.DRAFT.value:
            return
        if row.draft_status == DraftStatus.DONE.value:
            return
        row.draft_status = DraftStatus.RUNNING.value
        row.draft_error = None
        inputs = await gather_inputs(session, row.profile_id, row.job_id)

    profile, resume_text, job, reasons, gaps = inputs
    values: dict[str, Any]
    try:
        result = await drafting.draft_edits(profile, resume_text, job, reasons, gaps)
    except StructuredOutputError as exc:
        values = {"draft_status": DraftStatus.FAILED.value, "draft_error": str(exc)[:1000]}
    else:
        values = {
            "draft_status": DraftStatus.DONE.value,
            "edits": [e.model_dump(mode="json") for e in result.edits],
            "dropped_edits": [d.model_dump(mode="json") for d in result.dropped],
            "prompt_version": result.prompt_version,
        }
        logger.info(
            "tailoring draft done",
            extra={
                "tailored_resume_id": str(tailored_resume_id),
                "kept": len(result.edits),
                "dropped": len(result.dropped),
            },
        )

    async with session_scope() as session:
        row = await session.scalar(
            select(TailoredResume).where(TailoredResume.id == tailored_resume_id).with_for_update()
        )
        if row is None or row.status != TailoredResumeStatus.DRAFT.value:
            return  # replaced or decided while drafting
        for key, value in values.items():
            setattr(row, key, value)


# --- decisions -----------------------------------------------------------------------


def _require_open(row: TailoredResume) -> None:
    if row.status != TailoredResumeStatus.DRAFT.value:
        raise ConflictError(f"This tailored resume is already {row.status}.")


def _require_drafted(row: TailoredResume) -> None:
    if row.draft_status != DraftStatus.DONE.value:
        raise ConflictError(f"The draft is not ready (it is {row.draft_status}).")


async def decide_edit(
    session: AsyncSession, tailored_resume_id: uuid.UUID, edit_index: int, accept: bool
) -> TailoredResume:
    row = await get_row(session, tailored_resume_id, for_update=True)
    _require_open(row)
    _require_drafted(row)
    edits = [dict(e) for e in row.edits or []]
    if not 0 <= edit_index < len(edits):
        raise NotFoundError(f"No edit {edit_index}.")
    edits[edit_index]["accepted"] = accept
    row.edits = edits
    await session.flush()
    await session.refresh(row)
    return row


def file_key_for(row: TailoredResume) -> str:
    return f"tailored-resumes/{row.profile_id}/{row.id}.pdf"


async def approve(session: AsyncSession, tailored_resume_id: uuid.UUID) -> TailoredResume:
    """Build the final resume from accepted edits only, store the PDF, lock the row.

    Edits still undecided count as rejected and are recorded so.
    """
    row = await get_row(session, tailored_resume_id, for_update=True)
    _require_open(row)
    _require_drafted(row)
    edits = [TailoredEdit.model_validate(e) for e in row.edits or []]
    for edit in edits:
        if edit.accepted is None:
            edit.accepted = False
    record = await people_service.get_profile(session, row.profile_id)
    profile = ProfileData.model_validate(record.model_dump(include=set(ProfileData.model_fields)))
    final = apply_edits(profile, edits)
    job = await jobs_service.get(session, row.job_id)
    pdf = render_pdf(final, title=f"{final.contact.full_name or 'Resume'} - {job.title}")
    stored = await get_file_store().put(file_key_for(row), pdf, content_type=PDF_TYPE)
    row.edits = [e.model_dump(mode="json") for e in edits]
    row.file_key = stored.key
    row.status = TailoredResumeStatus.APPROVED.value
    row.decided_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    return row


async def reject(session: AsyncSession, tailored_resume_id: uuid.UUID) -> TailoredResume:
    row = await get_row(session, tailored_resume_id, for_update=True)
    _require_open(row)
    row.status = TailoredResumeStatus.REJECTED.value
    row.decided_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    return row


async def read_file(session: AsyncSession, tailored_resume_id: uuid.UUID) -> bytes:
    row = await get_row(session, tailored_resume_id)
    if row.file_key is None:
        raise NotFoundError("This tailored resume has no file yet; approve it first.")
    return await get_file_store().get(row.file_key)


# --- applications --------------------------------------------------------------------


def _is_hosted(job: JobRecord) -> bool:
    return job.origin is JobOrigin.HOSTED or job.source is JobSourceKind.HOSTED


def _application_view(app_row: Application, job: JobRecord, *, created: bool) -> ApplicationView:
    return ApplicationView(
        id=app_row.id,
        profile_id=app_row.profile_id,
        job_id=app_row.job_id,
        tailored_resume_id=app_row.tailored_resume_id,
        channel=ApplicationChannel(app_row.channel),
        status=ApplicationStatus(app_row.status),
        submitted_at=app_row.submitted_at,
        posting_url=None if _is_hosted(job) else job.url,
        created=created,
    )


async def record_application(
    session: AsyncSession, tailored_resume_id: uuid.UUID
) -> ApplicationView:
    """Record that the person applied to the draft's job with the approved resume.

    A public job is recorded as applied externally (channel ``external``)
    with the posting link. One application per (profile, job): a second call
    returns the first one. A hosted job is refused (P3-S4): the person applies
    through ``/api/applications`` so the company receives it.
    """
    row = await get_row(session, tailored_resume_id)
    if row.status != TailoredResumeStatus.APPROVED.value:
        raise ConflictError("Approve the tailored resume before applying with it.")
    job = await jobs_service.get(session, row.job_id)
    if _is_hosted(job):  # P3-S4: hosted applications live in companies, where the company sees them
        raise ConflictError(
            "This job takes applications in the product: apply with POST /api/applications.",
            code="apply_in_product",
            details={"apply_path": "/api/applications", "job_id": str(job.id)},
        )
    existing = await session.scalar(
        select(Application).where(
            Application.profile_id == row.profile_id, Application.job_id == row.job_id
        )
    )
    if existing is not None:
        return _application_view(existing, job, created=False)
    hosted = _is_hosted(job)
    app_row = Application(
        profile_id=row.profile_id,
        job_id=row.job_id,
        tailored_resume_id=row.id,
        channel=(ApplicationChannel.HOSTED if hosted else ApplicationChannel.EXTERNAL).value,
        status=ApplicationStatus.SUBMITTED.value,
        submitted_at=datetime.now(UTC),
    )
    session.add(app_row)
    await session.flush()
    await session.refresh(app_row)
    return _application_view(app_row, job, created=True)


# --- lists ---------------------------------------------------------------------------


async def _jobs(session: AsyncSession, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, JobRecord]:
    return {j.id: j for j in await jobs_service.get_many(session, list(dict.fromkeys(job_ids)))}


async def list_for_profile(
    session: AsyncSession, profile_id: uuid.UUID
) -> list[TailoredResumeSummary]:
    rows = list(
        await session.scalars(
            select(TailoredResume)
            .where(TailoredResume.profile_id == profile_id)
            .order_by(TailoredResume.created_at.desc(), TailoredResume.id.desc())
        )
    )
    applied = set(
        await session.scalars(
            select(Application.tailored_resume_id).where(Application.profile_id == profile_id)
        )
    )
    from app.companies import service as companies_service  # P3-S4 (late: companies imports us)

    hosted_jobs = await companies_service.applied_job_ids(session, profile_id)
    jobs = await _jobs(session, [r.job_id for r in rows])
    out: list[TailoredResumeSummary] = []
    for r in rows:
        job = jobs.get(r.job_id)
        out.append(
            TailoredResumeSummary(
                id=r.id,
                job_id=r.job_id,
                job_title=job.title if job else None,
                company_name=job.company.name if job else None,
                status=TailoredResumeStatus(r.status),
                draft_status=DraftStatus(r.draft_status),
                edit_count=len(r.edits or []),
                applied=r.id in applied or r.job_id in hosted_jobs,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
        )
    return out


async def list_applications(
    session: AsyncSession, profile_id: uuid.UUID
) -> list[ApplicationSummary]:
    rows = list(
        await session.scalars(
            select(Application)
            .where(Application.profile_id == profile_id)
            .order_by(Application.created_at.desc(), Application.id.desc())
        )
    )
    jobs = await _jobs(session, [r.job_id for r in rows])
    out: list[ApplicationSummary] = []
    for r in rows:
        job = jobs.get(r.job_id)
        view = ApplicationView(
            id=r.id,
            profile_id=r.profile_id,
            job_id=r.job_id,
            tailored_resume_id=r.tailored_resume_id,
            channel=ApplicationChannel(r.channel),
            status=ApplicationStatus(r.status),
            submitted_at=r.submitted_at,
            posting_url=None if job is None or _is_hosted(job) else job.url,
            created=False,
        )
        out.append(
            ApplicationSummary(
                **view.model_dump(),
                job_title=job.title if job else None,
                company_name=job.company.name if job else None,
            )
        )
    return out
