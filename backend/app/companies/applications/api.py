"""Application routes (P3-S4).

Company side, inside ``/api/companies``: a role's applications, open one,
download the resume, set a status, and the role's public page. Candidate
side, at ``/api/applications``: what applying shares, apply, list, read,
withdraw.
"""

from __future__ import annotations

import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import CurrentMember
from app.companies.applications import service
from app.companies.applications.schemas import (
    ApplyIn,
    ApplyOptions,
    CandidateApplication,
    CompanyApplication,
    CompanyApplicationList,
    PublicPage,
    StatusIn,
)
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session

DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
User_ = Annotated[CurrentUser, Depends(get_current_user)]

company_router = APIRouter(tags=["company_applications"])
candidate_router = APIRouter(prefix="/applications", tags=["applications"])


# --- company side -------------------------------------------------------------------


@company_router.get("/roles/{role_id}/applications")
async def list_role_applications(
    role_id: uuid.UUID, session: DbSession, member: CurrentMember
) -> CompanyApplicationList:
    """Applications to one role, newest first (withdrawn ones are not listed).
    No contact details here: open one to read them."""
    return await service.list_for_role(session, member, role_id)


@company_router.get("/roles/{role_id}/public-page")
async def role_public_page(
    role_id: uuid.UUID, session: DbSession, member: CurrentMember
) -> PublicPage:
    """The shareable public page of a published role. 409 ``not_published``."""
    page = await service.public_page(session, member, role_id)
    await session.commit()
    return page


@company_router.get("/applications/{application_id}")
async def open_application(
    application_id: uuid.UUID, session: DbSession, member: CurrentMember
) -> CompanyApplication:
    """One application with the contact details and the resume link. The first
    read records "opened" and tells the candidate."""
    view, messages = await service.open_application(session, member, application_id)
    await session.commit()
    await service.send_all(messages)
    return view


@company_router.get(
    "/applications/{application_id}/resume",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def download_resume(
    application_id: uuid.UUID, session: DbSession, member: CurrentMember
) -> Response:
    """The resume file the candidate chose to send."""
    data, name, content_type = await service.resume_file(session, member, application_id)
    await session.commit()
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@company_router.post("/applications/{application_id}/status")
async def set_application_status(
    application_id: uuid.UUID, body: StatusIn, session: DbSession, member: CurrentMember
) -> CompanyApplication:
    """``reviewing``, ``interview``, ``rejected`` or ``offer``. Also opens it."""
    view, messages = await service.set_status(session, member, application_id, body.status)
    await session.commit()
    await service.send_all(messages)
    return view


# --- candidate side -----------------------------------------------------------------


@candidate_router.get("/options")
async def apply_options(
    session: DbSession, user: User_, job_id: Annotated[uuid.UUID, Query()]
) -> ApplyOptions:
    """Show this before the Apply button: the consent text, the resumes the
    person can send, and whether they can apply (with the reason if not)."""
    return await service.apply_options(session, user.id, job_id)


@candidate_router.post("", status_code=201)
async def apply(body: ApplyIn, session: DbSession, user: User_) -> CandidateApplication:
    """Apply with an approved tailored resume for this job, or (no
    ``tailored_resume_id``) the primary resume."""
    view, messages = await service.apply(session, user.id, body.job_id, body.tailored_resume_id)
    await session.commit()
    await service.send_all(messages)
    return view


@candidate_router.get("")
async def list_my_applications(session: DbSession, user: User_) -> list[CandidateApplication]:
    return await service.list_mine(session, user.id)


@candidate_router.get("/{application_id}")
async def read_my_application(
    application_id: uuid.UUID, session: DbSession, user: User_
) -> CandidateApplication:
    return await service.get_mine(session, user.id, application_id)


@candidate_router.post("/{application_id}/withdraw")
async def withdraw_application(
    application_id: uuid.UUID, session: DbSession, user: User_
) -> CandidateApplication:
    """Until the company opens it: 409 ``already_opened`` after."""
    view = await service.withdraw(session, user.id, application_id)
    await session.commit()
    return view
