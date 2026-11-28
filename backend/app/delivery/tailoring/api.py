"""HTTP routes for resume tailoring, under ``/api/delivery``.

Every route acts for the signed-in user, on their own profile only. Another
user's tailored resume answers 404, so the routes do not reveal what exists.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import quotas
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session
from app.core.errors import NotFoundError
from app.delivery.tailoring import drafts, service
from app.delivery.tailoring.schemas import (
    ApplicationList,
    ApplicationView,
    TailoredResumeList,
    TailoredResumeView,
)
from app.people import service as people_service

router = APIRouter(tags=["tailoring"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
User = Annotated[CurrentUser, Depends(get_current_user)]


class DraftIn(BaseModel):
    job_id: uuid.UUID


class DecisionIn(BaseModel):
    accept: bool


class ApplicationIn(BaseModel):
    tailored_resume_id: uuid.UUID


async def _own(session: AsyncSession, user: CurrentUser, tailored_resume_id: uuid.UUID) -> None:
    if not await drafts.owned_by(session, tailored_resume_id, user.id):
        raise NotFoundError("No such tailored resume.")


@router.get("/tailored-resumes", response_model=TailoredResumeList)
async def list_drafts(session: Session, user: User) -> TailoredResumeList:
    """The caller's tailored resumes, newest first. Empty without a profile."""
    profile = await people_service.get_profile_for_user(session, user.id)
    if profile is None:
        return TailoredResumeList(items=[])
    return TailoredResumeList(items=await service.list_for_profile(session, profile.id))


@router.get("/applications", response_model=ApplicationList)
async def list_applications(session: Session, user: User) -> ApplicationList:
    """The caller's applications, newest first. Empty without a profile."""
    profile = await people_service.get_profile_for_user(session, user.id)
    if profile is None:
        return ApplicationList(items=[])
    return ApplicationList(items=await service.list_applications(session, profile.id))


@router.post(
    "/tailored-resumes", status_code=status.HTTP_202_ACCEPTED, response_model=TailoredResumeView
)
async def start_draft(body: DraftIn, session: Session, user: User) -> TailoredResumeView:
    profile = await people_service.get_profile_for_user(session, user.id)
    if profile is None:
        raise NotFoundError("Make a profile first.")
    await quotas.spend(session, "tailoring_draft", user_id=user.id)  # L3
    view = await service.create_draft(session, profile_id=profile.id, job_id=body.job_id)
    await session.commit()
    return view


@router.get("/tailored-resumes/{tailored_resume_id}", response_model=TailoredResumeView)
async def read_draft(
    tailored_resume_id: uuid.UUID, session: Session, user: User
) -> TailoredResumeView:
    await _own(session, user, tailored_resume_id)
    return await service.get(session, tailored_resume_id)


@router.put(
    "/tailored-resumes/{tailored_resume_id}/edits/{edit_index}", response_model=TailoredResumeView
)
async def decide(
    tailored_resume_id: uuid.UUID, edit_index: int, body: DecisionIn, session: Session, user: User
) -> TailoredResumeView:
    await _own(session, user, tailored_resume_id)
    view = await service.decide_edit(session, tailored_resume_id, edit_index, body.accept)
    await session.commit()
    return view


@router.post("/tailored-resumes/{tailored_resume_id}/approve", response_model=TailoredResumeView)
async def approve(
    tailored_resume_id: uuid.UUID, session: Session, user: User
) -> TailoredResumeView:
    await _own(session, user, tailored_resume_id)
    view = await service.approve(session, tailored_resume_id)
    await session.commit()
    return view


@router.post("/tailored-resumes/{tailored_resume_id}/reject", response_model=TailoredResumeView)
async def reject(tailored_resume_id: uuid.UUID, session: Session, user: User) -> TailoredResumeView:
    await _own(session, user, tailored_resume_id)
    view = await service.reject(session, tailored_resume_id)
    await session.commit()
    return view


@router.get("/tailored-resumes/{tailored_resume_id}/file")
async def download(tailored_resume_id: uuid.UUID, session: Session, user: User) -> Response:
    await _own(session, user, tailored_resume_id)
    data = await service.get_file(session, tailored_resume_id)
    return Response(
        content=data,
        media_type=drafts.PDF_TYPE,
        headers={"Content-Disposition": f'attachment; filename="resume-{tailored_resume_id}.pdf"'},
    )


@router.post("/applications", status_code=status.HTTP_201_CREATED, response_model=ApplicationView)
async def apply(body: ApplicationIn, session: Session, user: User) -> ApplicationView:
    await _own(session, user, body.tailored_resume_id)
    view = await service.record_application(session, body.tailored_resume_id)
    await session.commit()
    return view
