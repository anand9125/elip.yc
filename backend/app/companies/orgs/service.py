"""Organizations: access requests, admin approval, members, invitations, profile.

Called by ``orgs.api`` and re-exported where other modules need it through
``app.companies.service``.

Tables outside ``companies`` (``users.role``, the ``companies`` row,
``audit_log``) are written through lightweight table clauses, not their
models, because their modules have no service function for it yet (see the
P3-S1 report, "Change requests").
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, column, delete, func, insert, or_, select, table, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.companies.models import Organization, OrgMember
from app.companies.orgs.models import OrgInvitation
from app.contracts.enums import OrganizationAccess, OrgMemberRole, UserRole
from app.core import audit as core_audit
from app.core import userdata
from app.core.auth import CurrentUser
from app.core.auth_config import get_auth_settings
from app.core.config import get_settings
from app.core.email import EmailMessage, get_email_sender
from app.core.email_layout import Action, EmailLayout, Paragraph, layout_message
from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.ids import uuid7
from app.core.users import get_user_email

log = logging.getLogger(__name__)

INVITATION_TTL = timedelta(days=7)

OWNER = OrgMemberRole.OWNER.value
MEMBER = OrgMemberRole.MEMBER.value
APPROVED = OrganizationAccess.APPROVED.value
PENDING = OrganizationAccess.PENDING.value

# Lightweight clauses for tables other modules own (no model import).
_users = table("users", column("id"), column("role"))
_companies = table("companies", column("id"), column("name"), column("domain"))

_DOMAIN = re.compile(r"^(?=.{3,255}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# --- helpers ------------------------------------------------------------------------


def now() -> datetime:
    return datetime.now(UTC)


def normalise_domain(value: str) -> str:
    """``https://www.Acme.com/jobs`` -> ``acme.com``. Raises 400 on anything else."""
    domain = value.strip().lower()
    domain = re.sub(r"^[a-z][a-z0-9+.-]*://", "", domain)
    domain = domain.split("/")[0].split("?")[0].split("#")[0].split("@")[-1].split(":")[0]
    domain = domain.removeprefix("www.").rstrip(".")
    if not _DOMAIN.match(domain):
        raise BadRequestError("That is not a company domain, e.g. acme.com.", code="bad_domain")
    return domain


def normalise_email(value: str) -> str:
    email = value.strip().lower()
    if not _EMAIL.match(email):
        raise BadRequestError("That is not an email address.", code="bad_email")
    return email


def email_in_domain(email: str, domain: str | None) -> bool:
    if not domain:
        return False
    host = email.rsplit("@", 1)[-1]
    return host == domain or host.endswith("." + domain)


def state_of(org: Organization) -> str:
    """``approved``, ``pending``, ``rejected`` or ``closed``."""
    if org.closed_at is not None:
        return "closed"
    if org.access == APPROVED:
        return "approved"
    if org.rejected_at is not None:
        return "rejected"
    return "pending"


async def audit(
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    await core_audit.record(
        session,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        before=before,
        after=after,
    )


def org_email(
    to: str, subject: str, paragraphs: list[str], kind: str, action: tuple[str, str] | None = None
) -> EmailMessage:
    """A company-access email in the shared layout (L4)."""
    return layout_message(
        EmailLayout(
            title=subject,
            blocks=[Paragraph(p) for p in paragraphs],
            action=Action(*action) if action else None,
        ),
        to=to,
        subject=subject,
        tags={"kind": kind},
    )


async def _send_email(
    to: str | None,
    subject: str,
    paragraphs: list[str],
    kind: str,
    action: tuple[str, str] | None = None,
) -> None:
    if not to:
        return
    try:
        await get_email_sender().send(org_email(to, subject, paragraphs, kind, action))
    except Exception:  # the in-app notification is the record; email is best effort
        log.exception("orgs: could not send %s email", kind)


async def _make_company_member(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Candidates become company members; admins stay admins."""
    await session.execute(
        update(_users)
        .where(_users.c.id == user_id, _users.c.role == UserRole.CANDIDATE.value)
        .values(role=UserRole.COMPANY_MEMBER.value)
    )


async def _company_for_domain(session: AsyncSession, name: str, domain: str) -> uuid.UUID:
    """The ``companies`` row for the domain, created when there is none."""
    found = await session.scalar(select(_companies.c.id).where(_companies.c.domain == domain))
    if found is not None:
        return uuid.UUID(str(found))
    company_id = uuid7()
    await session.execute(insert(_companies).values(id=company_id, name=name, domain=domain))
    return company_id


async def get_organization(session: AsyncSession, organization_id: uuid.UUID) -> Organization:
    org = await session.get(Organization, organization_id)
    if org is None:
        raise NotFoundError("Organization not found.")
    return org


async def _owner_ids(session: AsyncSession, organization_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        await session.scalars(
            select(OrgMember.user_id).where(
                OrgMember.organization_id == organization_id, OrgMember.role == OWNER
            )
        )
    )


async def _notify_owners(
    session: AsyncSession,
    org: Organization,
    kind: str,
    subject: str,
    paragraphs: list[str],
    action: tuple[str, str] | None = None,
) -> None:
    from app.delivery import service as delivery

    payload = {
        "organization_id": str(org.id),
        "name": org.name,
        "reason": org.decision_reason,
        "message": subject,
    }
    for owner_id in await _owner_ids(session, org.id):
        await delivery.notify(session, owner_id, kind, payload)
        await _send_email(
            await get_user_email(session, owner_id), subject, paragraphs, kind, action
        )


# --- access requests and approval ----------------------------------------------------


async def request_access(
    session: AsyncSession, user: CurrentUser, *, name: str, domain: str, note: str | None
) -> Organization:
    """A pending organization with the caller as owner. One organization per domain."""
    name = name.strip()
    if not name:
        raise BadRequestError("Give the company's name.", code="bad_name")
    domain = normalise_domain(domain)
    # L3: only someone at the domain may ask for it. Otherwise anyone could squat
    # a company's domain, or probe "domain_taken" to learn who uses the product.
    if (
        get_settings().company_require_work_email
        and user.role is not UserRole.ADMIN
        and not email_in_domain(user.email, domain)
    ):
        raise BadRequestError(f"Ask with your work email at {domain}.", code="email_outside_domain")
    if await session.scalar(select(Organization.id).where(Organization.domain == domain)):
        raise ConflictError(
            "An organization for this domain already exists. Ask its owner to invite you.",
            code="domain_taken",
        )
    if await session.scalar(select(OrgMember.id).where(OrgMember.user_id == user.id)):
        raise ConflictError("You already belong to an organization.", code="already_member")
    org = Organization(
        name=name,
        domain=domain,
        note=(note or "").strip() or None,
        access=PENDING,
        company_id=await _company_for_domain(session, name, domain),
    )
    session.add(org)
    await session.flush()
    session.add(OrgMember(organization_id=org.id, user_id=user.id, role=OWNER))
    await _make_company_member(session, user.id)
    await audit(
        session, user.id, "organization.requested", "organizations", org.id,
        after={"name": name, "domain": domain},
    )  # fmt: skip
    if get_settings().company_auto_approve:
        # No admin step: the request is approved as it arrives. The audit row has
        # no actor, which is how an automatic approval is told from an admin's.
        org.access = APPROVED
        org.decided_at = now()
        org.decision_reason = "Approved automatically"
        await audit(
            session, None, "organization.approved", "organizations", org.id,
            before={"state": "pending"},
            after={"state": "approved", "reason": org.decision_reason},
        )  # fmt: skip
    await session.flush()
    return org


async def list_organizations(session: AsyncSession, state: str | None) -> list[Organization]:
    orgs = list(
        await session.scalars(
            select(Organization).order_by(Organization.created_at, Organization.id)
        )
    )
    return [o for o in orgs if state is None or state_of(o) == state]


async def approve(
    session: AsyncSession, admin: CurrentUser, organization_id: uuid.UUID, reason: str | None
) -> Organization:
    org = await get_organization(session, organization_id)
    if org.closed_at is not None:
        raise ConflictError("This organization is closed.", code="organization_closed")
    before = {"state": state_of(org)}
    org.access = APPROVED
    org.rejected_at = None
    org.decided_at = now()
    org.decision_reason = (reason or "").strip() or None
    await session.flush()
    await audit(
        session, admin.id, "organization.approved", "organizations", org.id,
        before=before, after={"state": "approved", "reason": org.decision_reason},
    )  # fmt: skip
    await _notify_owners(
        session,
        org,
        "organization.approved",
        f"{org.name} is approved",
        [
            f"Your company access for {org.name} ({org.domain}) is approved.",
            "Describe your first role in your own words and we will build its shortlist.",
        ],
        action=("Start hiring", f"{get_auth_settings().web_origin}/company"),
    )
    return org


async def reject(
    session: AsyncSession, admin: CurrentUser, organization_id: uuid.UUID, reason: str
) -> Organization:
    reason = reason.strip()
    if not reason:
        raise BadRequestError("Give a reason for the rejection.", code="reason_required")
    org = await get_organization(session, organization_id)
    before = {"state": state_of(org)}
    org.access = PENDING
    org.rejected_at = now()
    org.decided_at = org.rejected_at
    org.decision_reason = reason
    await session.flush()
    await audit(
        session, admin.id, "organization.rejected", "organizations", org.id,
        before=before, after={"state": "rejected", "reason": reason},
    )  # fmt: skip
    await _notify_owners(
        session,
        org,
        "organization.rejected",
        f"Your company access request for {org.name}",
        [
            f"We could not approve company access for {org.name} ({org.domain}).",
            f"Reason: {reason}",
            "If something has changed, reply to this email.",
        ],
        action=("See your request", f"{get_auth_settings().web_origin}/company"),
    )
    return org


async def set_admin_options(
    session: AsyncSession,
    admin: CurrentUser,
    organization_id: uuid.UUID,
    *,
    allow_any_email_domain: bool,
) -> Organization:
    org = await get_organization(session, organization_id)
    before = {"allow_any_email_domain": org.allow_any_email_domain}
    org.allow_any_email_domain = allow_any_email_domain
    await session.flush()
    await audit(
        session, admin.id, "organization.options_changed", "organizations", org.id,
        before=before, after={"allow_any_email_domain": allow_any_email_domain},
    )  # fmt: skip
    return org


# --- profile ------------------------------------------------------------------------


async def update_profile(
    session: AsyncSession,
    actor: CurrentUser,
    organization_id: uuid.UUID,
    *,
    name: str | None,
    description: str | None,
) -> Organization:
    """Owners edit the name and the short description. The domain is fixed."""
    org = await get_organization(session, organization_id)
    before = {"name": org.name, "description": org.description}
    if name is not None:
        if not name.strip():
            raise BadRequestError("The name cannot be empty.", code="bad_name")
        org.name = name.strip()
    if description is not None:
        org.description = description.strip() or None
    await session.flush()
    await audit(
        session, actor.id, "organization.profile_changed", "organizations", org.id,
        before=before, after={"name": org.name, "description": org.description},
    )  # fmt: skip
    return org


# --- members ------------------------------------------------------------------------


@dataclass(frozen=True)
class MemberRow:
    user_id: uuid.UUID
    email: str | None
    role: str
    joined_at: datetime


async def list_members(session: AsyncSession, organization_id: uuid.UUID) -> list[MemberRow]:
    rows = (
        await session.scalars(
            select(OrgMember)
            .where(OrgMember.organization_id == organization_id)
            .order_by(OrgMember.created_at, OrgMember.id)
        )
    ).all()
    return [
        MemberRow(m.user_id, await get_user_email(session, m.user_id), m.role, m.created_at)
        for m in rows
    ]


async def _member_row(
    session: AsyncSession, organization_id: uuid.UUID, user_id: uuid.UUID
) -> OrgMember:
    row = await session.scalar(
        select(OrgMember).where(
            OrgMember.organization_id == organization_id, OrgMember.user_id == user_id
        )
    )
    if row is None:
        raise NotFoundError("No such member.")
    return row


def _last_owner() -> ConflictError:
    return ConflictError(
        "An organization needs at least one owner. Make someone else an owner first.",
        code="last_owner",
    )


async def change_role(
    session: AsyncSession,
    actor: CurrentUser,
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    role: OrgMemberRole,
) -> OrgMember:
    row = await _member_row(session, organization_id, user_id)
    demoting = row.role == OWNER and role.value != OWNER
    if demoting and len(await _owner_ids(session, organization_id)) <= 1:
        raise _last_owner()
    before = {"role": row.role}
    row.role = role.value
    await session.flush()
    await audit(
        session, actor.id, "org_member.role_changed", "org_members", row.id,
        before=before, after={"role": row.role, "user_id": str(user_id)},
    )  # fmt: skip
    return row


async def remove_member(
    session: AsyncSession, actor: CurrentUser, organization_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    row = await _member_row(session, organization_id, user_id)
    if row.role == OWNER and len(await _owner_ids(session, organization_id)) <= 1:
        raise _last_owner()
    await audit(
        session, actor.id, "org_member.removed", "org_members", row.id,
        before={"role": row.role, "user_id": str(user_id)},
    )  # fmt: skip
    await session.delete(row)
    await session.flush()


# --- invitations --------------------------------------------------------------------


def _signature(invitation_id: uuid.UUID) -> str:
    key = get_auth_settings().secret
    return hmac.new(key, f"org-invitation:{invitation_id}".encode(), hashlib.sha256).hexdigest()


def invitation_token(invitation_id: uuid.UUID) -> str:
    return f"{invitation_id}.{_signature(invitation_id)}"


def _parse_token(token: str) -> uuid.UUID:
    bad = BadRequestError("This invitation link is not valid.", code="invitation_invalid")
    raw_id, _, signature = token.strip().partition(".")
    try:
        invitation_id = uuid.UUID(raw_id)
    except ValueError:
        raise bad from None
    if not hmac.compare_digest(signature, _signature(invitation_id)):
        raise bad
    return invitation_id


async def invite(
    session: AsyncSession, actor: CurrentUser, organization_id: uuid.UUID, email: str
) -> OrgInvitation:
    """Create an invitation and email the link. The answer is the same whether or not
    the email has an account."""
    org = await get_organization(session, organization_id)
    email = normalise_email(email)
    if not org.allow_any_email_domain and not email_in_domain(email, org.domain):
        raise BadRequestError(
            f"Only addresses at {org.domain} can be invited.", code="email_outside_domain"
        )
    # Older open invitations for the same address end; only the newest link works.
    await session.execute(
        update(OrgInvitation)
        .where(
            OrgInvitation.organization_id == org.id,
            OrgInvitation.email == email,
            OrgInvitation.accepted_at.is_(None),
            OrgInvitation.revoked_at.is_(None),
        )
        .values(revoked_at=now())
    )
    row = OrgInvitation(
        organization_id=org.id, email=email, invited_by=actor.id, expires_at=now() + INVITATION_TTL
    )
    session.add(row)
    await session.flush()
    await audit(
        session, actor.id, "org_invitation.created", "org_invitations", row.id,
        after={"email": email},
    )  # fmt: skip
    link = f"{get_auth_settings().web_origin}/company/join?token={invitation_token(row.id)}"
    await _send_email(
        email,
        f"Join {org.name}",
        [
            f"You are invited to join {org.name} as a member.",
            f"Sign in with this email address ({email}), then open the link.",
            f"The link works once and ends in {INVITATION_TTL.days} days.",
        ],
        "org.invitation",
        action=(f"Join {org.name}", link),
    )
    return row


async def list_invitations(
    session: AsyncSession, organization_id: uuid.UUID
) -> list[OrgInvitation]:
    return list(
        await session.scalars(
            select(OrgInvitation)
            .where(
                OrgInvitation.organization_id == organization_id,
                OrgInvitation.accepted_at.is_(None),
                OrgInvitation.revoked_at.is_(None),
                OrgInvitation.expires_at > now(),
            )
            .order_by(OrgInvitation.created_at)
        )
    )


async def revoke_invitation(
    session: AsyncSession, user: CurrentUser, organization_id: uuid.UUID, invitation_id: uuid.UUID
) -> None:
    """End an open invitation: its link stops working at once (L4)."""
    row = await session.scalar(
        select(OrgInvitation)
        .where(
            OrgInvitation.id == invitation_id,
            OrgInvitation.organization_id == organization_id,
        )
        .with_for_update()
    )
    if row is None or row.revoked_at is not None:
        raise NotFoundError("No such open invitation.")
    if row.accepted_at is not None:
        raise ConflictError(
            "This invitation was already used. Remove the member instead.",
            code="invitation_used",
        )
    row.revoked_at = now()
    await session.flush()
    await audit(
        session, user.id, "org_invitation.revoked", "org_invitations", row.id,
        before={"email": row.email},
    )  # fmt: skip


async def accept_invitation(session: AsyncSession, user: CurrentUser, token: str) -> OrgMember:
    invitation_id = _parse_token(token)
    row = await session.scalar(
        select(OrgInvitation).where(OrgInvitation.id == invitation_id).with_for_update()
    )
    if row is None or row.revoked_at is not None:
        raise BadRequestError("This invitation link is not valid.", code="invitation_invalid")
    if row.accepted_at is not None:
        raise BadRequestError("This invitation was already used.", code="invitation_used")
    if row.expires_at <= now():
        raise BadRequestError(
            "This invitation has expired. Ask for a new one.", code="invitation_expired"
        )
    if user.email.strip().lower() != row.email:
        raise ForbiddenError(
            "This invitation is for another email address. Sign in with that address.",
            code="invitation_wrong_email",
        )
    org = await get_organization(session, row.organization_id)
    if org.access != APPROVED or org.closed_at is not None:
        raise ForbiddenError(
            "This organization is not open for members.", code="organization_pending"
        )
    other = await session.scalar(
        select(OrgMember.organization_id).where(OrgMember.user_id == user.id)
    )
    if other is not None and other != org.id:
        raise ConflictError("You already belong to another organization.", code="already_member")
    member = await session.scalar(
        select(OrgMember).where(OrgMember.organization_id == org.id, OrgMember.user_id == user.id)
    )
    if member is None:
        member = OrgMember(organization_id=org.id, user_id=user.id, role=MEMBER)
        session.add(member)
    row.accepted_at = now()
    row.accepted_by = user.id
    await _make_company_member(session, user.id)
    await session.flush()
    await audit(
        session, user.id, "org_invitation.accepted", "org_invitations", row.id,
        after={"organization_id": str(org.id)},
    )  # fmt: skip
    return member


# --- privacy ------------------------------------------------------------------------


def is_member_expr(
    organization_id: uuid.UUID, user_id: ColumnElement[uuid.UUID] | InstrumentedAttribute[uuid.UUID]
) -> ColumnElement[bool]:
    """True in SQL when ``user_id`` (e.g. ``Profile.user_id``) is a member of the
    organization. ``people.privacy.visible_to`` uses it to hide a member's own
    profile from their organization."""
    return (
        select(OrgMember.id)
        .where(OrgMember.organization_id == organization_id, OrgMember.user_id == user_id)
        .exists()
    )


# --- export and delete (B37) ---------------------------------------------------------


def _invitations_about(user_id: uuid.UUID, email: str | None) -> ColumnElement[bool]:
    conds: list[ColumnElement[bool]] = [
        OrgInvitation.invited_by == user_id,
        OrgInvitation.accepted_by == user_id,
    ]
    if email:
        conds.append(OrgInvitation.email == email.lower())
    return or_(*conds)


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Invitations sent to, sent by or accepted by the person."""
    email = await get_user_email(session, user_id)
    return {
        "org_invitations": await userdata.rows(
            session, select(OrgInvitation).where(_invitations_about(user_id, email))
        )
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Invitations to the person go; those they sent lose the link to them. An
    organization whose last owner this is gets closed, not left ownerless.
    (Memberships themselves are deleted by ``companies.service.delete_for_user``.)"""
    out = userdata.Deletion()
    email = await get_user_email(session, user_id)
    owned = list(
        await session.scalars(
            select(OrgMember.organization_id).where(
                OrgMember.user_id == user_id, OrgMember.role == OWNER
            )
        )
    )
    for organization_id in owned:
        others = await session.scalar(
            select(func.count())
            .select_from(OrgMember)
            .where(
                OrgMember.organization_id == organization_id,
                OrgMember.role == OWNER,
                OrgMember.user_id != user_id,
            )
        )
        if not others:
            await session.execute(
                update(Organization)
                .where(Organization.id == organization_id)
                .values(closed_at=now(), access=PENDING)
            )
            await audit(
                session, None, "organization.closed", "organizations", organization_id,
                after={"reason": "last owner deleted their account"},
            )  # fmt: skip
    if email:
        ids = list(
            await session.scalars(
                select(OrgInvitation.id).where(OrgInvitation.email == email.lower())
            )
        )
        out.entity_ids += ids
        await session.execute(delete(OrgInvitation).where(OrgInvitation.email == email.lower()))
    await session.execute(
        update(OrgInvitation).where(OrgInvitation.invited_by == user_id).values(invited_by=None)
    )
    await session.execute(
        update(OrgInvitation).where(OrgInvitation.accepted_by == user_id).values(accepted_by=None)
    )
    return out
