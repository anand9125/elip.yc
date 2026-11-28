"""Resume upload and the parse that turns a resume into the profile.

Upload checks and extracts the text at once (so a scan fails with a clear
error before anything is stored), stores the file through ``core.files``,
and enqueues the parse. The same file uploaded again by the same person is
recognised by its SHA-256 and is not parsed again.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import session_scope
from app.core.errors import NotFoundError
from app.core.files import get_file_store
from app.core.ids import uuid7
from app.core.queue import enqueue
from app.llm import EmbeddingError, LlmError, StructuredOutputError
from app.people import profiles
from app.people.extract import ResumeFormat, ResumeUnreadableError, extract_resume
from app.people.models import Profile, Resume
from app.people.parsing import parse_resume
from app.people.status import ResumeParseStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UploadResult:
    resume: Resume
    duplicate: bool  # the same file was already uploaded; nothing new was parsed


def _safe_name(name: str | None, fmt: ResumeFormat) -> str:
    base = (name or "").replace("\\", "/").split("/")[-1].strip() or f"resume.{fmt.value}"
    return base[:200]


async def _enqueue_parse(session: AsyncSession, resume_id: uuid.UUID) -> None:
    from app.people.tasks import parse_resume_task

    with contextlib.suppress(AlreadyEnqueued):
        await enqueue(
            session,
            parse_resume_task,
            queueing_lock=f"people.parse_resume:{resume_id}",
            resume_id=str(resume_id),
        )


async def enqueue_embed(session: AsyncSession, profile_id: uuid.UUID) -> None:
    from app.people.tasks import embed_profile_task

    with contextlib.suppress(AlreadyEnqueued):
        await enqueue(
            session,
            embed_profile_task,
            queueing_lock=f"people.embed_profile:{profile_id}",
            profile_id=str(profile_id),
        )


async def upload(
    session: AsyncSession, user_id: uuid.UUID, data: bytes, file_name: str | None
) -> UploadResult:
    extracted = extract_resume(data, file_name)
    profile = await profiles.get_or_create_for_user(session, user_id)
    digest = hashlib.sha256(data).hexdigest()

    existing = await session.scalar(
        select(Resume)
        .where(Resume.profile_id == profile.id, Resume.sha256 == digest)
        .order_by(Resume.created_at.desc())
        .limit(1)
    )
    if existing is not None:
        if existing.parse_status == ResumeParseStatus.FAILED.value:
            existing.parse_status = ResumeParseStatus.PENDING.value
            existing.parse_error = None
            await session.flush()
            await _enqueue_parse(session, existing.id)
        return UploadResult(resume=existing, duplicate=True)

    resume_id = uuid7()
    stored = await get_file_store().put(
        f"resumes/{profile.id}/{resume_id}.{extracted.format.value}",
        data,
        content_type=extracted.content_type,
    )
    # The newest upload becomes the primary resume.
    await session.execute(
        update(Resume)
        .where(Resume.profile_id == profile.id, Resume.is_primary.is_(True))
        .values(is_primary=False, updated_at=datetime.now(UTC))
    )
    await session.flush()
    row = Resume(
        id=resume_id,
        profile_id=profile.id,
        file_key=stored.key,
        file_name=_safe_name(file_name, extracted.format),
        content_type=extracted.content_type,
        size_bytes=stored.size,
        sha256=digest,
        parsed_text=extracted.text,
        is_primary=True,
        parse_status=ResumeParseStatus.PENDING.value,
    )
    session.add(row)
    await session.flush()
    await _enqueue_parse(session, row.id)
    await session.refresh(row)
    return UploadResult(resume=row, duplicate=False)


async def get_for_user(session: AsyncSession, user_id: uuid.UUID, resume_id: uuid.UUID) -> Resume:
    row = await session.scalar(
        select(Resume)
        .join(Profile, Profile.id == Resume.profile_id)
        .where(Resume.id == resume_id, Profile.user_id == user_id)
    )
    if row is None:
        raise NotFoundError("Resume not found.")
    return row


async def list_for_user(
    session: AsyncSession, user_id: uuid.UUID, *, limit: int, offset: int
) -> list[Resume]:
    return list(
        await session.scalars(
            select(Resume)
            .join(Profile, Profile.id == Resume.profile_id)
            .where(Profile.user_id == user_id)
            .order_by(Resume.created_at.desc(), Resume.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )


async def _set_status(
    resume_id: uuid.UUID, status: ResumeParseStatus, error: str | None = None
) -> None:
    async with session_scope() as session:
        await session.execute(
            update(Resume)
            .where(Resume.id == resume_id)
            .values(parse_status=status.value, parse_error=error, updated_at=datetime.now(UTC))
        )


async def run_parse(resume_id: uuid.UUID) -> ResumeParseStatus:
    """Parse one resume and, if it is the primary one, rebuild the profile from it.

    Idempotent: a resume already parsed is left alone. A resume with no
    usable text, or a reply that fails validation twice, ends ``failed``
    without a retry. A provider failure is re-raised so the queue retries it.
    """
    async with session_scope() as session:
        row = await session.get(Resume, resume_id)
        if row is None:
            logger.warning("parse: no such resume", extra={"resume_id": str(resume_id)})
            return ResumeParseStatus.FAILED
        if row.parse_status == ResumeParseStatus.DONE.value:
            return ResumeParseStatus.DONE
        text = row.parsed_text or ""
        row.parse_status = ResumeParseStatus.PARSING.value
        row.parse_error = None

    try:
        result = await parse_resume(text)
    except (ResumeUnreadableError, StructuredOutputError) as exc:
        await _set_status(resume_id, ResumeParseStatus.FAILED, str(exc)[:500])
        return ResumeParseStatus.FAILED
    except LlmError as exc:
        await _set_status(resume_id, ResumeParseStatus.FAILED, f"{type(exc).__name__}: {exc}"[:500])
        raise

    async with session_scope() as session:
        row = await session.get(Resume, resume_id, with_for_update=True)
        if row is None:
            return ResumeParseStatus.FAILED
        row.parsed_json = result.profile.model_dump(mode="json")
        row.grounding_drops = [drop.as_dict() for drop in result.drops]
        row.parse_prompt_version = result.prompt_version
        row.parsed_at = datetime.now(UTC)
        row.parse_status = ResumeParseStatus.DONE.value
        row.parse_error = None
        profile_id = row.profile_id
        if row.is_primary:
            profile = await profiles.get_row(session, profile_id)
            await profiles.write_data(session, profile, result.profile)

    if row.is_primary:
        try:
            async with session_scope() as session:
                profile = await profiles.get_row(session, profile_id)
                await profiles.embed_profile(session, profile)
        except EmbeddingError as exc:
            logger.warning(
                "profile embedding failed; queued for retry",
                extra={"profile_id": str(profile_id), "error": str(exc)},
            )
            async with session_scope() as session:
                await enqueue_embed(session, profile_id)
    return ResumeParseStatus.DONE


async def run_embed(profile_id: uuid.UUID) -> bool:
    async with session_scope() as session:
        row = await session.get(Profile, profile_id)
        if row is None:
            return False
        return await profiles.embed_profile(session, row)
