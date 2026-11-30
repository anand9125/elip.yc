"""HTTP routes for organizations, under ``/api/companies``."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import CurrentMember, Membership, get_membership
from app.companies.models import Organization
from app.companies.orgs import service
from app.contracts.enums import OrgMemberRole, UserRole
from app.core import ratelimit
from app.core.auth import CurrentUser, get_current_user, require_role
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import ForbiddenError

router = APIRouter()

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
User = Annotated[CurrentUser, Depends(get_current_user)]
Admin = Annotated[CurrentUser, Depends(require_role(UserRole.ADMIN))]
State = Literal["pending", "approved", "rejected", "closed"]


# --- schemas ------------------------------------------------------------------------


class AccessRequestIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    domain: str = Field(min_length=3, max_length=255)
    note: str | None = Field(default=None, max_length=2000)


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    domain: str | None
    description: str | None
    state: State
    access: str
    decision_reason: str | None
    created_at: datetime


class AdminOrganizationOut(OrganizationOut):
    note: str | None
    allow_any_email_domain: bool
    company_id: uuid.UUID | None


class MeOut(BaseModel):
    """``membership`` is null for someone with no organization: route them to the request form."""

    membership: MembershipOut | None
    organization: OrganizationOut | None
    # True when a request is approved as it arrives (COMPANY_AUTO_APPROVE): the web
    # app then asks for the company and the first role in one guided setup.
    instant_access: bool = False


class MembershipOut(BaseModel):
    organization_id: uuid.UUID
    role: str
    access: str


class DecisionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class RejectIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class AdminOptionsIn(BaseModel):
    allow_any_email_domain: bool


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str | None
    role: str
    joined_at: datetime


class RoleIn(BaseModel):
    role: OrgMemberRole


class InviteIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    expires_at: datetime


class InviteSentOut(BaseModel):
    sent: bool = True
    email: str
    expires_at: datetime


class AcceptIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


MeOut.model_rebuild()


def _org_out(org: Organization) -> OrganizationOut:
    return OrganizationOut(
        id=org.id,
        name=org.name,
        domain=org.domain,
        description=org.description,
        state=service.state_of(org),
        access=org.access,
        decision_reason=org.decision_reason,
        created_at=org.created_at,
    )


def _admin_out(org: Organization) -> AdminOrganizationOut:
    return AdminOrganizationOut(
        **_org_out(org).model_dump(),
        note=org.note,
        allow_any_email_domain=org.allow_any_email_domain,
        company_id=org.company_id,
    )


def _require_owner(member: Membership) -> None:
    if member.role != OrgMemberRole.OWNER.value:
        raise ForbiddenError("Only an owner can do this.", code="owner_only")


# --- the caller ---------------------------------------------------------------------


@router.get("/me", response_model=MeOut)
async def me(session: Session, user: User) -> MeOut:
    """The caller's membership and the organization's state (for routing in the web app)."""
    membership = await get_membership(session, user.id)
    instant = get_settings().company_auto_approve
    if membership is None:
        return MeOut(membership=None, organization=None, instant_access=instant)
    org = await service.get_organization(session, membership.organization_id)
    return MeOut(
        instant_access=instant,
        membership=MembershipOut(
            organization_id=membership.organization_id,
            role=membership.role,
            access=membership.access,
        ),
        organization=_org_out(org),
    )


@router.post("/access-requests", response_model=OrganizationOut, status_code=201)
async def request_access(session: Session, user: User, body: AccessRequestIn) -> OrganizationOut:
    ratelimit.access_requests_per_user.hit(str(user.id))  # L3: each lands in the admin queue
    org = await service.request_access(
        session, user, name=body.name, domain=body.domain, note=body.note
    )
    await session.commit()
    await session.refresh(org)
    return _org_out(org)


@router.post("/invitations/accept", response_model=MembershipOut)
async def accept_invitation(session: Session, user: User, body: AcceptIn) -> MembershipOut:
    member = await service.accept_invitation(session, user, body.token)
    await session.commit()
    org = await service.get_organization(session, member.organization_id)
    return MembershipOut(organization_id=org.id, role=member.role, access=org.access)


# --- admin --------------------------------------------------------------------------


@router.get("/admin/organizations", response_model=list[AdminOrganizationOut])
async def admin_list(
    session: Session, _: Admin, state: Annotated[State | None, Query()] = "pending"
) -> list[AdminOrganizationOut]:
    return [_admin_out(o) for o in await service.list_organizations(session, state)]


@router.post("/admin/organizations/{organization_id}/approve", response_model=AdminOrganizationOut)
async def admin_approve(
    session: Session, admin: Admin, organization_id: uuid.UUID, body: DecisionIn
) -> AdminOrganizationOut:
    org = await service.approve(session, admin, organization_id, body.reason)
    await session.commit()
    await session.refresh(org)
    return _admin_out(org)


@router.post("/admin/organizations/{organization_id}/reject", response_model=AdminOrganizationOut)
async def admin_reject(
    session: Session, admin: Admin, organization_id: uuid.UUID, body: RejectIn
) -> AdminOrganizationOut:
    org = await service.reject(session, admin, organization_id, body.reason)
    await session.commit()
    await session.refresh(org)
    return _admin_out(org)


@router.patch("/admin/organizations/{organization_id}", response_model=AdminOrganizationOut)
async def admin_options(
    session: Session, admin: Admin, organization_id: uuid.UUID, body: AdminOptionsIn
) -> AdminOrganizationOut:
    org = await service.set_admin_options(
        session, admin, organization_id, allow_any_email_domain=body.allow_any_email_domain
    )
    await session.commit()
    await session.refresh(org)
    return _admin_out(org)


# --- one organization (members) -----------------------------------------------------


@router.get("/organizations/{organization_id}", response_model=OrganizationOut)
async def get_profile(session: Session, member: CurrentMember) -> OrganizationOut:
    return _org_out(await service.get_organization(session, member.organization_id))


@router.patch("/organizations/{organization_id}", response_model=OrganizationOut)
async def edit_profile(
    session: Session, user: User, member: CurrentMember, body: ProfileIn
) -> OrganizationOut:
    _require_owner(member)
    org = await service.update_profile(
        session, user, member.organization_id, name=body.name, description=body.description
    )
    await session.commit()
    await session.refresh(org)
    return _org_out(org)


@router.get("/organizations/{organization_id}/members", response_model=list[MemberOut])
async def list_members(session: Session, member: CurrentMember) -> list[MemberOut]:
    rows = await service.list_members(session, member.organization_id)
    return [
        MemberOut(user_id=r.user_id, email=r.email, role=r.role, joined_at=r.joined_at)
        for r in rows
    ]


@router.patch("/organizations/{organization_id}/members/{user_id}", response_model=MemberOut)
async def change_role(
    session: Session, user: User, member: CurrentMember, user_id: uuid.UUID, body: RoleIn
) -> MemberOut:
    _require_owner(member)
    row = await service.change_role(session, user, member.organization_id, user_id, body.role)
    await session.commit()
    await session.refresh(row)
    email = next(
        (
            m.email
            for m in await service.list_members(session, row.organization_id)
            if m.user_id == user_id
        ),
        None,
    )
    return MemberOut(user_id=row.user_id, email=email, role=row.role, joined_at=row.created_at)


@router.delete(
    "/organizations/{organization_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_member(
    session: Session, user: User, member: CurrentMember, user_id: uuid.UUID
) -> None:
    if user_id != user.id:  # anyone may leave; only owners remove others
        _require_owner(member)
    await service.remove_member(session, user, member.organization_id, user_id)
    await session.commit()


@router.get("/organizations/{organization_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(session: Session, member: CurrentMember) -> list[InvitationOut]:
    _require_owner(member)
    rows = await service.list_invitations(session, member.organization_id)
    return [InvitationOut(id=r.id, email=r.email, expires_at=r.expires_at) for r in rows]


@router.delete("/organizations/{organization_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(
    session: Session, user: User, member: CurrentMember, invitation_id: uuid.UUID
) -> None:
    """Owners only: the link stops working at once; the colleague is not told."""
    _require_owner(member)
    await service.revoke_invitation(session, user, member.organization_id, invitation_id)
    await session.commit()


@router.post(
    "/organizations/{organization_id}/invitations", response_model=InviteSentOut, status_code=202
)
async def invite(
    session: Session, user: User, member: CurrentMember, body: InviteIn
) -> InviteSentOut:
    """Always 202 with the same body: it never says whether the email has an account."""
    _require_owner(member)
    ratelimit.invitations_per_org.hit(str(member.organization_id))  # L3: each sends an email
    row = await service.invite(session, user, member.organization_id, body.email)
    await session.commit()
    return InviteSentOut(email=row.email, expires_at=row.expires_at)
