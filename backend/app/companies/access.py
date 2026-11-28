"""Who may act for an organization (the access contract in ``P3-wave1-rules.md``).

P3-S1 owns this file; this is the minimal version of exactly that contract,
written by P3-S2 so roles can be built before P3-S1 merges.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.models import Organization, OrgMember
from app.contracts import OrganizationAccess, UserRole
from app.core.auth import CurrentUser
from app.core.errors import ForbiddenError, NotFoundError


@dataclass(frozen=True)
class Membership:
    organization_id: uuid.UUID
    user_id: uuid.UUID
    role: str  # "owner" | "member"
    access: str  # the organization's access: "pending" | "approved"


async def get_membership(session: AsyncSession, user_id: uuid.UUID) -> Membership | None:
    """The user's (first) organization membership, or None."""
    row = (
        await session.execute(
            select(OrgMember, Organization.access)
            .join(Organization, Organization.id == OrgMember.organization_id)
            .where(OrgMember.user_id == user_id)
            .order_by(OrgMember.created_at, OrgMember.id)
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    member, access = row
    return Membership(member.organization_id, member.user_id, member.role, access)


async def require_member(
    session: AsyncSession, user: CurrentUser, organization_id: uuid.UUID | None = None
) -> Membership:
    """The user's membership of ``organization_id`` (or of any organization).

    404 when the user is not a member; 403 ``organization_pending`` when the
    organization is not approved. Admins pass for any organization.
    """
    if organization_id is None:
        found = await get_membership(session, user.id)
        if found is None:
            raise NotFoundError()
    else:
        row = (
            await session.execute(
                select(OrgMember, Organization.access)
                .join(Organization, Organization.id == OrgMember.organization_id)
                .where(OrgMember.user_id == user.id, OrgMember.organization_id == organization_id)
            )
        ).first()
        if row is not None:
            found = Membership(organization_id, user.id, row[0].role, row[1])
        elif user.role is UserRole.ADMIN:
            access = await session.scalar(
                select(Organization.access).where(Organization.id == organization_id)
            )
            if access is None:
                raise NotFoundError()
            return Membership(organization_id, user.id, "owner", access)
        else:
            raise NotFoundError()
    if found.access != OrganizationAccess.APPROVED.value and user.role is not UserRole.ADMIN:
        raise ForbiddenError(
            "Your organization is waiting for approval.", code="organization_pending"
        )
    return found
