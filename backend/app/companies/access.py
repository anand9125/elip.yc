"""Who may act for an organization. Every company-side route and service checks here.

Contract (shared by P3-S1, P3-S2, P3-S3, P3-S5)::

    Membership(organization_id, user_id, role, access)
    await get_membership(session, user_id) -> Membership | None
    await require_member(session, user, organization_id=None) -> Membership

``require_member`` answers 404 when the user is not a member of that
organization (or of any, when ``organization_id`` is None), and 403 with code
``organization_pending`` when the organization is not approved (pending,
rejected or closed). Admins pass for any organization.

Routes use the dependency instead::

    member: CurrentMember            # organization_id taken from the path when present
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.models import Organization, OrgMember
from app.contracts.enums import OrganizationAccess, OrgMemberRole, UserRole
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session
from app.core.errors import ForbiddenError, NotFoundError


@dataclass(frozen=True)
class Membership:
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: str  # "owner" | "member"
    access: str  # the organization's access: "pending" | "approved"


async def _membership(
    session: AsyncSession, user_id: uuid.UUID, organization_id: uuid.UUID | None
) -> Membership | None:
    query = (
        select(OrgMember.organization_id, OrgMember.role, Organization.access)
        .join(Organization, Organization.id == OrgMember.organization_id)
        .where(OrgMember.user_id == user_id)
    )
    if organization_id is not None:
        query = query.where(OrgMember.organization_id == organization_id)
    # A person in several organizations: the oldest membership is "theirs".
    row = (
        await session.execute(query.order_by(OrgMember.created_at, OrgMember.id).limit(1))
    ).first()
    if row is None:
        return None
    return Membership(organization_id=row[0], user_id=user_id, role=row[1], access=row[2])


async def get_membership(session: AsyncSession, user_id: uuid.UUID) -> Membership | None:
    """The person's membership (the oldest, if several), whatever the organization's access."""
    return await _membership(session, user_id, None)


async def require_member(
    session: AsyncSession, user: CurrentUser, organization_id: uuid.UUID | None = None
) -> Membership:
    """The caller's membership of an approved organization; 404 or 403 otherwise.

    An admin who is not a member of ``organization_id`` gets a membership with
    role ``owner`` for that organization.
    """
    membership = await _membership(session, user.id, organization_id)
    if membership is None and user.role is UserRole.ADMIN and organization_id is not None:
        access = await session.scalar(
            select(Organization.access).where(Organization.id == organization_id)
        )
        if access is not None:
            membership = Membership(organization_id, user.id, OrgMemberRole.OWNER.value, access)
    if membership is None:
        raise NotFoundError("Organization not found.")
    if membership.access != OrganizationAccess.APPROVED.value and user.role is not UserRole.ADMIN:
        raise ForbiddenError(
            "Your organization is waiting for approval.", code="organization_pending"
        )
    return membership


async def current_member(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_session, scope="function")],
    organization_id: uuid.UUID | None = None,
) -> Membership:
    """FastAPI dependency: ``organization_id`` comes from the path (or the query) when present."""
    return await require_member(session, user, organization_id)


CurrentMember = Annotated[Membership, Depends(current_member)]
