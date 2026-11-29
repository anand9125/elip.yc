"""Introduction routes.

Company side, under ``/api/companies/introductions``: request, list by role,
read. Candidate side, under ``/api/introductions``: list mine, read, accept,
decline, show again, and the signed-link confirm step (no sign-in).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import CurrentMember
from app.companies.intros import service
from app.companies.intros.schemas import (
    CandidateIntroduction,
    CompanyIntroduction,
    DeclineBody,
    RequestBody,
    RespondBody,
    RespondPreview,
)
from app.companies.intros.tokens import TokenError, read_token
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session
from app.core.errors import BadRequestError

DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
User_ = Annotated[CurrentUser, Depends(get_current_user)]

company_router = APIRouter(prefix="/introductions", tags=["company_introductions"])
candidate_router = APIRouter(prefix="/introductions", tags=["introductions"])


# --- company side -------------------------------------------------------------------


@company_router.post("", status_code=201)
async def request_introduction(
    body: RequestBody, session: DbSession, user: User_, membership: CurrentMember
) -> CompanyIntroduction:
    view, messages = await service.request_introduction(
        session,
        membership,
        role_id=body.role_id,
        profile_id=body.profile_id,
        note=body.note,
        member_name=user.name,
    )
    await session.commit()
    await service.send_all(messages)
    return view


@company_router.get("")
async def list_for_role(
    session: DbSession,
    membership: CurrentMember,
    role_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[CompanyIntroduction]:
    """One role's introductions with ``role_id``; without it, the organization's."""
    out = await service.list_for_role(session, membership, role_id)
    await session.commit()  # expiries and withdrawals found while listing
    return out


@company_router.get("/{intro_id}")
async def read_for_company(
    intro_id: uuid.UUID, session: DbSession, membership: CurrentMember
) -> CompanyIntroduction:
    view = await service.get_for_company(session, membership, intro_id)
    await session.commit()
    return view


# --- candidate side -----------------------------------------------------------------


def _token(token: str) -> uuid.UUID:
    try:
        return read_token(token)
    except TokenError as exc:
        message = "This link has expired." if exc.code == "token_expired" else "Bad link."
        raise BadRequestError(message, code=exc.code) from None


@candidate_router.get("/respond")
async def preview_by_link(
    session: DbSession,
    token: Annotated[str, Query()],
    action: Annotated[str | None, Query(pattern="^(accept|decline)$")] = None,
) -> RespondPreview:
    """The confirm step a link in the email opens. It changes nothing."""
    row = await service.by_token(session, _token(token))
    await service.refresh(session, row)
    await session.commit()
    if row.withdrawn_at is not None:
        raise BadRequestError("This request was withdrawn.", code="withdrawn")
    view = await service.candidate_view(session, row)
    return RespondPreview(
        introduction=view, action=action, can_respond=view.status == service.REQUESTED
    )


@candidate_router.post("/respond")
async def respond_by_link(body: RespondBody, session: DbSession) -> CandidateIntroduction:
    row = await service.by_token(session, _token(body.token), lock=True)
    if body.decision == "accept":
        view, messages = await service.accept(session, row, None)
        await session.commit()
        await service.send_all(messages)
        return view
    view = await service.decline(session, row, None, body.reason)
    await session.commit()
    return view


@candidate_router.get("")
async def list_mine(session: DbSession, user: User_) -> list[CandidateIntroduction]:
    out = await service.list_mine(session, user.id)
    await session.commit()
    return out


@candidate_router.get("/{intro_id}")
async def read_mine(intro_id: uuid.UUID, session: DbSession, user: User_) -> CandidateIntroduction:
    out = await service.get_mine(session, user.id, intro_id)
    await session.commit()
    return out


@candidate_router.post("/{intro_id}/accept")
async def accept(intro_id: uuid.UUID, session: DbSession, user: User_) -> CandidateIntroduction:
    view, messages = await service.accept_mine(session, user.id, intro_id)
    await session.commit()
    await service.send_all(messages)
    return view


@candidate_router.post("/{intro_id}/decline")
async def decline(
    intro_id: uuid.UUID, body: DeclineBody, session: DbSession, user: User_
) -> CandidateIntroduction:
    view = await service.decline_mine(session, user.id, intro_id, body.reason)
    await session.commit()
    return view


@candidate_router.post("/{intro_id}/show-again")
async def show_again(intro_id: uuid.UUID, session: DbSession, user: User_) -> CandidateIntroduction:
    view = await service.show_again(session, user.id, intro_id)
    await session.commit()
    return view


__all__ = ["candidate_router", "company_router"]
