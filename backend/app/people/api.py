"""HTTP routes for the `people` module. Mounted at `/api/people` by `app.main`.

Every route acts for the signed-in user (``get_current_user``) and only on
that user's own profile, resumes and preferences. Another user's ids answer
404, so the routes do not reveal what exists.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    PreferenceData,
    PreferenceRecord,
    ProfileData,
    ProfileRecord,
    ProfileVisibility,
)
from app.core import quotas, users
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session
from app.core.errors import NotFoundError
from app.people import preferences, privacy, profiles, resumes
from app.people.extract import MAX_RESUME_BYTES, ResumeTooLargeError
from app.people.models import Profile, Resume
from app.people.status import ResumeParseStatus

router = APIRouter(prefix="/people", tags=["people"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
User = Annotated[CurrentUser, Depends(get_current_user)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


# --- response shapes ------------------------------------------------------------


class ResumeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    profile_id: uuid.UUID
    file_name: str | None
    content_type: str | None
    size_bytes: int | None
    sha256: str | None
    is_primary: bool
    parse_status: ResumeParseStatus
    parse_error: str | None
    parsed_at: datetime | None
    created_at: datetime


class UploadOut(BaseModel):
    resume: ResumeOut
    duplicate: bool = Field(description="True when this exact file was already uploaded")


class ResumeDetail(ResumeOut):
    parsed: ProfileData | None = None
    grounding_drops: list[dict[str, Any]] = Field(default_factory=list)


class Page[T](BaseModel):
    items: list[T]
    next_offset: int | None = None


class VisibilityIn(BaseModel):
    visibility: ProfileVisibility


class BlockIn(BaseModel):
    domain: str = Field(min_length=3, max_length=255, examples=["acme.com"])


class BlocksOut(BaseModel):
    domains: list[str]


def _page[T](items: list[T], limit: int, offset: int) -> Page[T]:
    return Page(items=items, next_offset=offset + limit if len(items) == limit else None)


async def _own_profile(session: AsyncSession, user: CurrentUser, profile_id: uuid.UUID) -> Profile:
    row = await session.get(Profile, profile_id)
    if row is None or row.user_id != user.id:
        raise NotFoundError("Profile not found.")
    return row


def _detail(row: Resume) -> ResumeDetail:
    return ResumeDetail(
        **ResumeOut.model_validate(row).model_dump(),
        parsed=ProfileData.model_validate(row.parsed_json) if row.parsed_json else None,
        grounding_drops=list(row.grounding_drops or []),
    )


# --- resumes ------------------------------------------------------------------------


@router.post("/resumes", status_code=status.HTTP_202_ACCEPTED)
async def upload_resume(
    session: Session, user: User, file: Annotated[UploadFile, File()]
) -> UploadOut:
    """Upload a PDF or DOCX (at most 5 MB). Parsing runs in the background:
    poll ``GET /resumes/{id}`` for ``parse_status``."""
    data = await file.read(MAX_RESUME_BYTES + 1)
    if len(data) > MAX_RESUME_BYTES:
        raise ResumeTooLargeError()
    await quotas.spend(session, "resume_upload", user_id=user.id)  # L3
    result = await resumes.upload(session, user.id, data, file.filename)
    return UploadOut(resume=ResumeOut.model_validate(result.resume), duplicate=result.duplicate)


@router.get("/resumes")
async def list_resumes(
    session: Session, user: User, limit: Limit = 20, offset: Offset = 0
) -> Page[ResumeOut]:
    rows = await resumes.list_for_user(session, user.id, limit=limit, offset=offset)
    return _page([ResumeOut.model_validate(r) for r in rows], limit, offset)


@router.get("/resumes/{resume_id}")
async def get_resume(session: Session, user: User, resume_id: uuid.UUID) -> ResumeDetail:
    """The resume, its parse status, what it parsed into and what grounding dropped."""
    return _detail(await resumes.get_for_user(session, user.id, resume_id))


@router.get("/resumes/{resume_id}/file")
async def get_resume_file(session: Session, user: User, resume_id: uuid.UUID) -> Response:
    """The resume file as the person uploaded it, to look at or save.

    A PDF is shown in place; any other type is sent as a download, so the
    browser never renders an uploaded file as a page.
    """
    from app.core.files import get_file_store

    row = await resumes.get_for_user(session, user.id, resume_id)  # not theirs -> 404
    data = await get_file_store().get(row.file_key)
    is_pdf = row.content_type == "application/pdf"
    name = "".join(c for c in (row.file_name or "resume") if c.isalnum() or c in " ._-()")[:120]
    return Response(
        content=data,
        media_type="application/pdf" if is_pdf else "application/octet-stream",
        headers={
            "Content-Disposition": f'{"inline" if is_pdf else "attachment"}; filename="{name or "resume"}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# --- profile ------------------------------------------------------------------------


@router.get(
    "/profile",
    response_model=ProfileRecord,
    responses={204: {"description": "No profile yet (only with `optional=true`)"}},
)
async def get_my_profile(
    session: Session, user: User, optional: bool = False
) -> ProfileRecord | Response:
    """The signed-in user's profile. 404 until they upload a resume or save one;
    with ``optional=true`` the answer is 204 instead, so a brand-new person's
    screens do not log a failed request (L4)."""
    row = await session.scalar(select(Profile).where(Profile.user_id == user.id))
    if row is None:
        if optional:
            return Response(status_code=204)
        raise NotFoundError("You have no profile yet.")
    return await profiles.to_record(session, row)


@router.get("/profiles/{profile_id}")
async def get_profile(session: Session, user: User, profile_id: uuid.UUID) -> ProfileRecord:
    return await profiles.to_record(session, await _own_profile(session, user, profile_id))


@router.put("/profile")
async def save_my_profile(session: Session, user: User, body: ProfileData) -> ProfileRecord:
    """Create or replace the signed-in user's profile with ``body``."""
    row = await profiles.get_or_create_for_user(session, user.id)
    if await profiles.write_data(session, row, body):
        await resumes.enqueue_embed(session, row.id)
    await users.set_name_if_missing(session, user.id, body.contact.full_name)
    await session.refresh(row)
    return await profiles.to_record(session, row)


@router.put("/profiles/{profile_id}")
async def update_profile(
    session: Session, user: User, profile_id: uuid.UUID, body: ProfileData
) -> ProfileRecord:
    """Replace the profile with ``body`` (the owner's edit). A changed
    ``content_hash`` queues a new embedding."""
    row = await _own_profile(session, user, profile_id)
    if await profiles.write_data(session, row, body):
        await resumes.enqueue_embed(session, row.id)
    await users.set_name_if_missing(session, user.id, body.contact.full_name)
    await session.refresh(row)
    return await profiles.to_record(session, row)


@router.put("/profiles/{profile_id}/visibility")
async def set_visibility(
    session: Session, user: User, profile_id: uuid.UUID, body: VisibilityIn
) -> ProfileRecord:
    row = await _own_profile(session, user, profile_id)
    await privacy.set_visibility(session, row.id, body.visibility)
    await session.refresh(row)
    return await profiles.to_record(session, row)


# --- employer blocks ------------------------------------------------------------------


@router.get("/profiles/{profile_id}/blocks")
async def list_blocks(session: Session, user: User, profile_id: uuid.UUID) -> BlocksOut:
    row = await _own_profile(session, user, profile_id)
    return BlocksOut(domains=await privacy.list_blocks(session, row.id))


@router.post("/profiles/{profile_id}/blocks", status_code=status.HTTP_201_CREATED)
async def add_block(
    session: Session, user: User, profile_id: uuid.UUID, body: BlockIn
) -> BlocksOut:
    """Hide the profile from a company domain (and its subdomains)."""
    row = await _own_profile(session, user, profile_id)
    await privacy.add_block(session, row.id, body.domain)
    return BlocksOut(domains=await privacy.list_blocks(session, row.id))


@router.delete("/profiles/{profile_id}/blocks/{domain}")
async def remove_block(
    session: Session, user: User, profile_id: uuid.UUID, domain: str
) -> BlocksOut:
    row = await _own_profile(session, user, profile_id)
    await privacy.remove_block(session, row.id, domain)
    return BlocksOut(domains=await privacy.list_blocks(session, row.id))


# --- preferences ----------------------------------------------------------------------


@router.get("/profiles/{profile_id}/preferences")
async def list_preferences(
    session: Session,
    user: User,
    profile_id: uuid.UUID,
    include_closed: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[PreferenceRecord]:
    """Active rows by default, dealbreakers first. ``include_closed`` adds the history."""
    row = await _own_profile(session, user, profile_id)
    items = await preferences.list_for_profile(
        session, row.id, include_closed=include_closed, limit=limit, offset=offset
    )
    return _page(items, limit, offset)


@router.post("/profiles/{profile_id}/preferences", status_code=status.HTTP_201_CREATED)
async def create_preference(
    session: Session, user: User, profile_id: uuid.UUID, body: PreferenceData
) -> PreferenceRecord:
    row = await _own_profile(session, user, profile_id)
    return await preferences.create(session, row.id, body)


@router.put("/profiles/{profile_id}/preferences/{preference_id}")
async def replace_preference(
    session: Session,
    user: User,
    profile_id: uuid.UUID,
    preference_id: uuid.UUID,
    body: PreferenceData,
) -> PreferenceRecord:
    """Change a preference. The old row is closed and linked to the new one,
    which is returned."""
    row = await _own_profile(session, user, profile_id)
    return await preferences.replace(session, row.id, preference_id, body)


@router.delete("/profiles/{profile_id}/preferences/{preference_id}")
async def close_preference(
    session: Session, user: User, profile_id: uuid.UUID, preference_id: uuid.UUID
) -> PreferenceRecord:
    """Close a preference (it stays in the history)."""
    row = await _own_profile(session, user, profile_id)
    return await preferences.close(session, row.id, preference_id)
