"""Membership checks for every company-side route and service.

Minimal version of the contract in ``briefs/P3-wave1-rules.md``; P3-S1 owns
the real one and replaces this file on merge.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.models import Organization, OrgMember
from app.contracts.enums import OrganizationAccess, OrgMemberRole, UserRole
from app.core.auth import CurrentUser
from app.core.errors import ForbiddenError, NotFoundError


@dataclass(frozen=True)
class Membership:
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: str  # "owner" | "member"
    access: str  # the organization's access: "pending" | "approved"


async def get_membership(session: AsyncSession, user_id: uuid.UUID) -> Membership | None:
    row = (
        await session.execute(
            select(OrgMember.organization_id, OrgMember.role, Organization.access)
            .join(Organization, Organization.id == OrgMember.organization_id)
            .where(OrgMember.user_id == user_id)
            .order_by(OrgMember.created_at, OrgMember.id)
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    return Membership(organization_id=row[0], user_id=user_id, role=row[1], access=row[2])


async def require_member(
    session: AsyncSession, user: CurrentUser, organization_id: uuid.UUID | None = None
) -> Membership:
    """404 when not a member (of that organization, or of any); 403
    ``organization_pending`` when the organization is not approved. Admins pass."""
    if user.role is UserRole.ADMIN and organization_id is not None:
        access = await session.scalar(
            select(Organization.access).where(Organization.id == organization_id)
        )
        if access is None:
            raise NotFoundError()
        return Membership(organization_id, user.id, OrgMemberRole.OWNER.value, access)
    query = (
        select(OrgMember.organization_id, OrgMember.role, Organization.access)
        .join(Organization, Organization.id == OrgMember.organization_id)
        .where(OrgMember.user_id == user.id)
        .order_by(OrgMember.created_at, OrgMember.id)
        .limit(1)
    )
    if organization_id is not None:
        query = query.where(OrgMember.organization_id == organization_id)
    row = (await session.execute(query)).first()
    if row is None:
        raise NotFoundError()
    membership = Membership(organization_id=row[0], user_id=user.id, role=row[1], access=row[2])
    if membership.access != OrganizationAccess.APPROVED.value and user.role is not UserRole.ADMIN:
        raise ForbiddenError("Your organization is not approved yet.", code="organization_pending")
    return membership
