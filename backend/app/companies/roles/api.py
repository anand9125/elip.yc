"""HTTP routes for roles and shortlists, under ``/api/companies/roles``.

Every route goes through ``require_member``: a member of another organization
gets 404, a member of an organization still waiting for approval gets 403
``organization_pending``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import Membership, require_member
from app.companies.roles import service
from app.companies.roles.schemas import (
    CreateRole,
    FeedbackIn,
    FeedbackView,
    RoleView,
    ShortlistView,
    UpdateRole,
)
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session

router = APIRouter(prefix="/roles", tags=["companies"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
User = Annotated[CurrentUser, Depends(get_current_user)]
OrgParam = Annotated[uuid.UUID | None, Query(alias="organization_id")]


class RoleList(BaseModel):
    items: list[RoleView]


class Refreshed(BaseModel):
    shortlist_id: uuid.UUID
    status: str = "queued"


async def _member(session: AsyncSession, user: CurrentUser, org: uuid.UUID | None) -> Membership:
    return await require_member(session, user, org)


async def _member_for_role(
    session: AsyncSession, user: CurrentUser, role_id: uuid.UUID
) -> Membership:
    org = await service.role_organization(session, role_id)
    return await require_member(session, user, org)


@router.post("", status_code=201)
async def create_role(
    body: CreateRole, session: Session, user: User, organization_id: OrgParam = None
) -> RoleView:
    member = await _member(session, user, organization_id)
    return await service.create_role(session, member, user.id, body.description)


@router.get("")
async def list_roles(session: Session, user: User, organization_id: OrgParam = None) -> RoleList:
    member = await _member(session, user, organization_id)
    return RoleList(items=await service.list_roles(session, member))


@router.get("/{role_id}")
async def get_role(role_id: uuid.UUID, session: Session, user: User) -> RoleView:
    member = await _member_for_role(session, user, role_id)
    return service.view_of(await service.get_role_row(session, member, role_id))


@router.patch("/{role_id}")
async def update_role(
    role_id: uuid.UUID, body: UpdateRole, session: Session, user: User
) -> RoleView:
    member = await _member_for_role(session, user, role_id)
    return await service.update_role(session, member, user.id, role_id, body)


@router.post("/{role_id}/publish")
async def publish_role(role_id: uuid.UUID, session: Session, user: User) -> RoleView:
    member = await _member_for_role(session, user, role_id)
    return await service.publish_role(session, member, user.id, role_id)


@router.post("/{role_id}/pause")
async def pause_role(role_id: uuid.UUID, session: Session, user: User) -> RoleView:
    member = await _member_for_role(session, user, role_id)
    return await service.pause_role(session, member, user.id, role_id)


@router.post("/{role_id}/close")
async def close_role(role_id: uuid.UUID, session: Session, user: User) -> RoleView:
    member = await _member_for_role(session, user, role_id)
    return await service.close_role(session, member, user.id, role_id)


@router.get("/{role_id}/shortlist")
async def get_shortlist(role_id: uuid.UUID, session: Session, user: User) -> ShortlistView:
    member = await _member_for_role(session, user, role_id)
    return await service.get_shortlist(session, member, user.id, role_id)


@router.post("/{role_id}/shortlist/refresh", status_code=202)
async def refresh_shortlist(role_id: uuid.UUID, session: Session, user: User) -> Refreshed:
    member = await _member_for_role(session, user, role_id)
    return Refreshed(
        shortlist_id=await service.refresh_shortlist(session, member, user.id, role_id)
    )


@router.post("/{role_id}/shortlist/{profile_id}/feedback")
async def shortlist_feedback(
    role_id: uuid.UUID, profile_id: uuid.UUID, body: FeedbackIn, session: Session, user: User
) -> FeedbackView:
    member = await _member_for_role(session, user, role_id)
    return await service.record_feedback(session, member, user.id, role_id, profile_id, body)
