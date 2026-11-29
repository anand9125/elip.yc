"""Introductions: request, tell the person, decide, expire, withdraw.

Functions take the caller's session and never commit. Those that should send
email return the messages; the caller sends them after its commit, so no email
goes out for a change that was rolled back.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import Membership
from app.companies.intros import audit, emails
from app.companies.intros.config import get_intro_settings
from app.companies.intros.gate import company_view, contact_details
from app.companies.intros.schemas import CandidateIntroduction, CompanyIntroduction
from app.companies.models import (
    Introduction,
    Organization,
    OrgMember,
    Role,
    Shortlist,
    ShortlistStatus,
)
from app.contracts import MatchRecord, ProfileRecord
from app.contracts.enums import IntroductionStatus, OrgMemberRole, RoleStatus
from app.core import userdata, users
from app.core.email import EmailMessage, EmailSender, get_email_sender
from app.core.errors import ConflictError, NotFoundError, RateLimitedError
from app.delivery import service as delivery_service
from app.matching import service as matching_service
from app.people import service as people_service

log = logging.getLogger(__name__)

REQUESTED = IntroductionStatus.REQUESTED.value
ACCEPTED = IntroductionStatus.ACCEPTED.value
DECLINED = IntroductionStatus.DECLINED.value
EXPIRED = IntroductionStatus.EXPIRED.value

WITHDRAWN_HIDDEN = "hidden"  # the profile is hidden, or blocks the employer
WITHDRAWN_DELETED = "deleted"  # the person deleted their account


def _now() -> datetime:
    return datetime.now(UTC)


def _clip(text: str | None, limit: int) -> str | None:
    text = (text or "").strip()
    return text[:limit] or None


async def send_all(messages: Sequence[EmailMessage], sender: EmailSender | None = None) -> int:
    """Send after commit. A failure is logged, never raised: the decision stands."""
    sender = sender or get_email_sender()
    sent = 0
    for message in messages:
        try:
            await sender.send(message)
            sent += 1
        except Exception:
            log.exception("introduction email failed", extra={"tags": message.tags})
    return sent


# --- lookups ------------------------------------------------------------------------


async def _role_in_org(session: AsyncSession, role_id: uuid.UUID, org_id: uuid.UUID) -> Role:
    role = await session.get(Role, role_id)
    if role is None or role.organization_id != org_id:
        raise NotFoundError("No such role.")
    return role


async def _org_and_role(session: AsyncSession, row: Introduction) -> tuple[Organization, Role]:
    role = await session.get(Role, row.role_id)
    assert role is not None
    org = await session.get(Organization, role.organization_id)
    assert org is not None
    return org, role


def _role_title(role: Role) -> str:
    if role.title:
        return role.title
    data = role.structured_role or {}
    return str(data.get("title") or "open")


async def _shortlist_match(
    session: AsyncSession, role_id: uuid.UUID, profile_id: uuid.UUID
) -> MatchRecord | None:
    """The match for this person on the role's newest finished shortlist (P3-S8: a
    refresh that is queued or running does not hide the list the company sees)."""
    entries = await session.scalar(
        select(Shortlist.entries)
        .where(Shortlist.role_id == role_id, Shortlist.status == ShortlistStatus.DONE.value)
        .order_by(Shortlist.created_at.desc(), Shortlist.id.desc())
        .limit(1)
    )
    for match_id in entries or []:
        try:
            match = await matching_service.get_match(session, match_id)
        except NotFoundError:
            continue
        if match.profile_id == profile_id:
            return match
    return None


def _domain_of(email: str | None) -> str | None:
    return email.rsplit("@", 1)[-1].lower() if email and "@" in email else None


async def _works_there(session: AsyncSession, record: ProfileRecord, org: Organization) -> bool:
    company = (record.current_company or "").strip().lower()
    if org.name and company and company == org.name.strip().lower():
        return True
    domain = (org.domain or "").lower()
    if not domain:
        return False
    for email in (record.contact.email, await users.get_user_email(session, record.user_id)):
        got = _domain_of(email)
        if got and (got == domain or got.endswith("." + domain)):
            return True
    return False


def _org_rows(org_id: uuid.UUID) -> Select[Any]:
    return (
        select(Introduction.id)
        .join(Role, Role.id == Introduction.role_id)
        .where(Role.organization_id == org_id)
    )


async def _count(session: AsyncSession, stmt: Select[Any]) -> int:
    return int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)


async def _closed_without_ask(
    session: AsyncSession, role_id: uuid.UUID, profile_id: uuid.UUID
) -> bool:
    """A decline or no reply for this pair that the person has not reopened."""
    found = await session.scalar(
        select(Introduction.id)
        .where(
            Introduction.role_id == role_id,
            Introduction.profile_id == profile_id,
            Introduction.status.in_([DECLINED, EXPIRED]),
            Introduction.withdrawn_at.is_(None),
            Introduction.show_again_at.is_(None),
        )
        .limit(1)
    )
    return found is not None


async def excluded_profile_ids(session: AsyncSession, role_id: uuid.UUID) -> set[uuid.UUID]:
    """People not to show on this role's shortlist again: they declined or did not
    reply, and have not asked to be shown again. (For the shortlist builder.)"""
    rows = await session.scalars(
        select(Introduction.profile_id).where(
            Introduction.role_id == role_id,
            Introduction.status.in_([DECLINED, EXPIRED]),
            Introduction.withdrawn_at.is_(None),
            Introduction.show_again_at.is_(None),
            Introduction.profile_id.is_not(None),
        )
    )
    return {pid for pid in rows if pid is not None}


# --- state changes that happen on their own -----------------------------------------


async def _withdraw(
    session: AsyncSession, row: Introduction, reason: str, now: datetime | None = None
) -> None:
    row.status = EXPIRED
    row.withdrawn_at = now or _now()
    row.withdrawn_reason = reason
    await session.flush()
    await audit.record(session, "introduction.withdrawn", row.id, None, {"reason": reason})


async def _expire(session: AsyncSession, row: Introduction) -> None:
    row.status = EXPIRED
    await session.flush()
    await audit.record(session, "introduction.expired", row.id, None, {"status": EXPIRED})


async def refresh(session: AsyncSession, row: Introduction, now: datetime | None = None) -> None:
    """Bring an open request up to date: expire it when due, withdraw it when the
    organization may no longer see the person (hidden, blocked, gone)."""
    if row.status != REQUESTED:
        return
    now = now or _now()
    if row.profile_id is None:
        await _withdraw(session, row, WITHDRAWN_DELETED, now)
        return
    role = await session.get(Role, row.role_id)
    assert role is not None
    visible = await people_service.get_profile_for_company(
        session, row.profile_id, role.organization_id
    )
    if visible is None:
        await _withdraw(session, row, WITHDRAWN_HIDDEN, now)
    elif row.expires_at is not None and row.expires_at <= now:
        await _expire(session, row)


async def expire_and_sweep(session: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """The periodic task: expire what is due and withdraw what the person hid."""
    now = now or _now()
    rows = (
        await session.scalars(
            select(Introduction)
            .where(Introduction.status == REQUESTED)
            .order_by(Introduction.id)
            .with_for_update(skip_locked=True)
        )
    ).all()
    out = {"expired": 0, "withdrawn": 0}
    for row in rows:
        await refresh(session, row, now)
        if row.withdrawn_at is not None:
            out["withdrawn"] += 1
        elif row.status == EXPIRED:
            out["expired"] += 1
    return out


async def withdraw_for_profile(session: AsyncSession, profile_id: uuid.UUID) -> int:
    """Bring every open request to this person up to date now (the hook ``people``
    calls on hide or block, P3-S8): a request withdraws when its organization may
    no longer see the person. Returns how many were withdrawn."""
    rows = (
        await session.scalars(
            select(Introduction).where(
                Introduction.profile_id == profile_id, Introduction.status == REQUESTED
            )
        )
    ).all()
    withdrawn = 0
    for row in rows:
        await refresh(session, row)
        withdrawn += row.withdrawn_at is not None
    return withdrawn


# --- company side -------------------------------------------------------------------


async def request_introduction(
    session: AsyncSession,
    membership: Membership,
    *,
    role_id: uuid.UUID,
    profile_id: uuid.UUID,
    note: str | None,
    member_name: str | None = None,
    now: datetime | None = None,
) -> tuple[CompanyIntroduction, list[EmailMessage]]:
    settings = get_intro_settings()
    now = now or _now()
    org_id = membership.organization_id
    role = await _role_in_org(session, role_id, org_id)
    org = await session.get(Organization, org_id)
    assert org is not None
    if role.status == RoleStatus.CLOSED.value:
        raise ConflictError("This role is closed.", code="role_closed")

    unavailable = NotFoundError("This person is not available.", code="not_available")
    match = await _shortlist_match(session, role_id, profile_id)
    if match is None:
        raise NotFoundError("This person is not on the role's shortlist.", code="not_shortlisted")
    if await people_service.get_profile_for_company(session, profile_id, org_id) is None:
        raise unavailable
    record = await people_service.get_profile(session, profile_id)
    if await _works_there(session, record, org):
        raise unavailable

    # Bring this pair's open request up to date before deciding.
    for old in (
        await session.scalars(
            select(Introduction).where(
                Introduction.role_id == role_id,
                Introduction.profile_id == profile_id,
                Introduction.status == REQUESTED,
            )
        )
    ).all():
        await refresh(session, old, now)
    pair = select(Introduction.status).where(
        Introduction.role_id == role_id,
        Introduction.profile_id == profile_id,
        Introduction.withdrawn_at.is_(None),
    )
    statuses = set(await session.scalars(pair))
    if REQUESTED in statuses:
        raise ConflictError("There is already an open request.", code="already_requested")
    if ACCEPTED in statuses:
        raise ConflictError("You are already introduced.", code="already_introduced")
    if await _closed_without_ask(session, role_id, profile_id):
        raise unavailable

    open_rows = _org_rows(org_id).where(Introduction.status == REQUESTED)
    if await _count(session, open_rows) >= settings.max_open_per_org:
        raise RateLimitedError("Too many open requests.", code="limit_open_per_org")
    if await _count(session, open_rows.where(Role.id == role_id)) >= settings.max_open_per_role:
        raise RateLimitedError("Too many open requests on this role.", code="limit_open_per_role")
    since = now - timedelta(days=settings.per_person_window_days)
    to_person = _org_rows(org_id).where(
        Introduction.profile_id == profile_id, Introduction.created_at >= since
    )
    if await _count(session, to_person) >= settings.max_per_person_per_org:
        raise RateLimitedError(
            "You have asked to meet this person too often.", code="limit_per_person"
        )

    row = Introduction(
        role_id=role_id,
        profile_id=profile_id,
        match_id=match.id,
        requested_by=membership.user_id,
        status=REQUESTED,
        expires_at=now + timedelta(days=settings.expiry_days),
        note=_clip(note, settings.note_max_chars),
    )
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ConflictError("There is already an open request.", code="already_requested") from None
    await audit.record(
        session, "introduction.requested", row.id, membership.user_id, {"role_id": str(role_id)}
    )

    candidate = await candidate_view(session, row)
    await delivery_service.notify(
        session,
        record.user_id,
        "introduction_requested",
        {
            "introduction_id": str(row.id),
            "company": candidate.company,
            "role_title": candidate.role_title,
            "reasons": candidate.reasons,
            "appeal": candidate.appeal,
            "note": candidate.note,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "message": f"{candidate.company} would like to meet you",
        },
    )
    out: list[EmailMessage] = []
    to = await users.get_user_email(session, record.user_id)
    if to and row.expires_at is not None:
        out.append(
            emails.request_email(
                emails.RequestEmail(
                    intro_id=row.id,
                    to=to,
                    person_name=record.contact.full_name,
                    company=candidate.company,
                    role_title=candidate.role_title,
                    reasons=candidate.reasons,
                    appeal=candidate.appeal,
                    note=row.note,
                    member_name=member_name,
                    expires_at=row.expires_at,
                )
            )
        )
    view = await company_view(session, row, org_id)
    assert view is not None
    return view, out


async def list_for_role(
    session: AsyncSession, membership: Membership, role_id: uuid.UUID | None
) -> list[CompanyIntroduction]:
    """One role's introductions, or (``role_id`` None, P3-S8) every role's of the
    organization, newest first."""
    if role_id is not None:
        await _role_in_org(session, role_id, membership.organization_id)
        where = Introduction.role_id == role_id
    else:
        org_roles = select(Role.id).where(Role.organization_id == membership.organization_id)
        where = Introduction.role_id.in_(org_roles)
    rows = (
        await session.scalars(
            select(Introduction)
            .where(where)
            .order_by(Introduction.created_at.desc(), Introduction.id.desc())
        )
    ).all()
    out = []
    for row in rows:
        await refresh(session, row)
        view = await company_view(session, row, membership.organization_id)
        if view is not None:
            out.append(view)
    return out


async def get_for_company(
    session: AsyncSession, membership: Membership, intro_id: uuid.UUID
) -> CompanyIntroduction:
    row = await session.get(Introduction, intro_id)
    if row is None:
        raise NotFoundError()
    role = await session.get(Role, row.role_id)
    if role is None or role.organization_id != membership.organization_id:
        raise NotFoundError()
    await refresh(session, row)
    view = await company_view(session, row, membership.organization_id)
    if view is None:
        raise NotFoundError()
    if view.contact is not None:
        await audit.record(session, "introduction.contact_read", row.id, membership.user_id)
    return view


# --- candidate side -----------------------------------------------------------------


async def candidate_view(session: AsyncSession, row: Introduction) -> CandidateIntroduction:
    org, role = await _org_and_role(session, row)
    reasons: list[str] = []
    appeal = None
    if row.match_id is not None:
        try:
            match = await matching_service.get_match(session, row.match_id)
        except NotFoundError:
            match = None
        if match is not None:
            reasons = [
                emails.strip_citation(r) for r in [match.headline_reason, *match.reasons] if r
            ]
            reasons = list(dict.fromkeys(r for r in reasons if r))
            appeal = emails.strip_citation(match.appeal) if match.appeal else None
    return CandidateIntroduction(
        id=row.id,
        company=org.name,
        role_title=_role_title(role),
        status=row.status,
        reasons=reasons,
        appeal=appeal,
        note=row.note,
        requested_at=row.created_at,
        expires_at=row.expires_at,
        decided_at=row.decided_at,
        introduced_at=row.introduced_at,
        decline_reason=row.decline_reason,
        show_again_requested=row.show_again_at is not None,
    )


async def _my_profile_id(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID:
    pids = await people_service.profile_ids_for_user(session, user_id)
    if not pids:
        raise NotFoundError()
    return pids[0]


async def _mine(
    session: AsyncSession, user_id: uuid.UUID, intro_id: uuid.UUID, lock: bool = False
) -> Introduction:
    pid = await _my_profile_id(session, user_id)
    stmt = select(Introduction).where(Introduction.id == intro_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await session.scalar(stmt)
    if row is None or row.profile_id != pid or row.withdrawn_at is not None:
        raise NotFoundError()
    return row


async def list_mine(session: AsyncSession, user_id: uuid.UUID) -> list[CandidateIntroduction]:
    pids = await people_service.profile_ids_for_user(session, user_id)
    if not pids:
        return []
    rows = (
        await session.scalars(
            select(Introduction)
            .where(Introduction.profile_id.in_(pids))
            .order_by(Introduction.created_at.desc(), Introduction.id.desc())
        )
    ).all()
    out = []
    for row in rows:
        await refresh(session, row)
        if row.withdrawn_at is None:
            out.append(await candidate_view(session, row))
    return out


async def get_mine(
    session: AsyncSession, user_id: uuid.UUID, intro_id: uuid.UUID
) -> CandidateIntroduction:
    row = await _mine(session, user_id, intro_id)
    await refresh(session, row)
    if row.withdrawn_at is not None:
        raise NotFoundError()
    return await candidate_view(session, row)


async def _ensure_open(session: AsyncSession, row: Introduction) -> None:
    await refresh(session, row)
    if row.withdrawn_at is not None:
        raise NotFoundError()
    if row.status == EXPIRED:
        raise ConflictError("This request has expired.", code="expired")
    if row.status != REQUESTED:
        raise ConflictError("You have already decided.", code="already_decided")


async def accept(
    session: AsyncSession, row: Introduction, actor_id: uuid.UUID | None
) -> tuple[CandidateIntroduction, list[EmailMessage]]:
    await _ensure_open(session, row)
    now = _now()
    row.status = ACCEPTED
    row.decided_at = now
    row.introduced_at = now
    await session.flush()
    await audit.record(session, "introduction.accepted", row.id, actor_id, {"status": ACCEPTED})
    org, role = await _org_and_role(session, row)
    assert row.profile_id is not None
    record = await people_service.get_profile(session, row.profile_id)
    contact = await contact_details(session, row.profile_id)
    member_ids = [row.requested_by] if row.requested_by else []
    if not member_ids:
        member_ids = list(
            await session.scalars(
                select(OrgMember.user_id).where(
                    OrgMember.organization_id == org.id,
                    OrgMember.role == OrgMemberRole.OWNER.value,
                )
            )
        )
    member_emails = [e for e in [await users.get_user_email(session, m) for m in member_ids] if e]
    for member in member_ids:
        await delivery_service.notify(
            session,
            member,
            "introduction_accepted",
            {
                "introduction_id": str(row.id),
                "role_id": str(row.role_id),
                "message": "A candidate said yes to an introduction",
            },
        )
    person_email = await users.get_user_email(session, record.user_id)
    data = emails.AcceptedEmails(
        intro_id=row.id,
        company=org.name,
        role_title=_role_title(role),
        introduced_at=now,
        person_email=person_email or contact.email or "",
        person_name=contact.name,
        person_contact_email=contact.email,
        person_phone=contact.phone,
        member_emails=member_emails,
    )
    out = [emails.accepted_to_company(data, to) for to in member_emails]
    if data.person_email:
        out.insert(0, emails.accepted_to_person(data))
    return await candidate_view(session, row), out


async def decline(
    session: AsyncSession, row: Introduction, actor_id: uuid.UUID | None, reason: str | None
) -> CandidateIntroduction:
    await _ensure_open(session, row)
    row.status = DECLINED
    row.decided_at = _now()
    row.decline_reason = _clip(reason, get_intro_settings().reason_max_chars)
    await session.flush()
    # The reason stays out of the audit row and every company-facing payload.
    await audit.record(session, "introduction.declined", row.id, actor_id, {"status": DECLINED})
    if row.requested_by is not None:
        await delivery_service.notify(
            session,
            row.requested_by,
            "introduction_declined",
            {
                "introduction_id": str(row.id),
                "role_id": str(row.role_id),
                "message": "A candidate declined an introduction",
            },
        )
    return await candidate_view(session, row)


async def accept_mine(
    session: AsyncSession, user_id: uuid.UUID, intro_id: uuid.UUID
) -> tuple[CandidateIntroduction, list[EmailMessage]]:
    return await accept(session, await _mine(session, user_id, intro_id, lock=True), user_id)


async def decline_mine(
    session: AsyncSession, user_id: uuid.UUID, intro_id: uuid.UUID, reason: str | None
) -> CandidateIntroduction:
    row = await _mine(session, user_id, intro_id, lock=True)
    return await decline(session, row, user_id, reason)


async def show_again(
    session: AsyncSession, user_id: uuid.UUID, intro_id: uuid.UUID
) -> CandidateIntroduction:
    """After a decline or no reply: the person may be shown to this role again."""
    row = await _mine(session, user_id, intro_id, lock=True)
    await refresh(session, row)
    if row.status not in (DECLINED, EXPIRED):
        raise ConflictError("Only a declined or expired request can be reopened.")
    if row.show_again_at is None:
        row.show_again_at = _now()
        await session.flush()
        await audit.record(session, "introduction.show_again", row.id, user_id)
    return await candidate_view(session, row)


# --- by signed link (no sign-in) ----------------------------------------------------


async def by_token(session: AsyncSession, intro_id: uuid.UUID, lock: bool = False) -> Introduction:
    stmt = select(Introduction).where(Introduction.id == intro_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await session.scalar(stmt)
    if row is None or row.withdrawn_at is not None:
        raise NotFoundError()
    return row


# --- export and delete (B37, B39) ---------------------------------------------------


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Introductions to the person (with their own decline reasons) and those
    they requested as a company member."""
    pids = await people_service.profile_ids_for_user(session, user_id)
    cond = Introduction.requested_by == user_id
    if pids:
        cond = or_(Introduction.profile_id.in_(pids), cond)
    return {
        "introductions": await userdata.rows(
            session, select(Introduction).where(cond).order_by(Introduction.created_at)
        )
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """An open request is withdrawn; declined and expired ones are deleted; an
    accepted introduction is kept with no link to the person (B39: the
    organization, the role and the dates). Requests they made as a member lose
    their author."""
    out = userdata.Deletion()
    pids = await people_service.profile_ids_for_user(session, user_id)
    if pids:
        mine = Introduction.profile_id.in_(pids)
        out.entity_ids += list(await session.scalars(select(Introduction.id).where(mine)))
        await session.execute(delete(Introduction).where(mine, Introduction.status != ACCEPTED))
        await session.execute(
            update(Introduction)
            .where(and_(mine, Introduction.status == ACCEPTED))
            .values(profile_id=None, match_id=None, note=None, decline_reason=None)
        )
    await session.execute(
        update(Introduction).where(Introduction.requested_by == user_id).values(requested_by=None)
    )
    return out


# --- applications (P3-S4) -----------------------------------------------------------

WITHDRAWN_APPLICATION = "application_withdrawn"


async def introduce_by_application(
    session: AsyncSession, role_id: uuid.UUID, profile_id: uuid.UUID, at: datetime
) -> tuple[uuid.UUID, bool]:
    """An application to a hosted role counts as an accepted introduction (fee rules).

    Links an accepted introduction the pair already has; turns an open request
    into an accepted one dated ``at``; otherwise creates one, accepted at
    ``at``. Returns ``(introduction id, made by this application)``.
    """
    rows = (
        await session.scalars(
            select(Introduction)
            .where(
                Introduction.role_id == role_id,
                Introduction.profile_id == profile_id,
                Introduction.withdrawn_at.is_(None),
                Introduction.status.in_((ACCEPTED, REQUESTED)),
            )
            .order_by(Introduction.created_at)
            .with_for_update()
        )
    ).all()
    for row in rows:
        if row.status == ACCEPTED:
            return row.id, False
    for row in rows:
        row.status = ACCEPTED
        row.decided_at = at
        row.introduced_at = at
        await session.flush()
        await audit.record(
            session,
            "introduction.accepted",
            row.id,
            None,
            {"status": ACCEPTED, "via": "application"},
        )
        return row.id, False
    row = Introduction(
        role_id=role_id,
        profile_id=profile_id,
        requested_by=None,
        status=ACCEPTED,
        decided_at=at,
        introduced_at=at,
    )
    session.add(row)
    await session.flush()
    await audit.record(
        session, "introduction.accepted", row.id, None, {"status": ACCEPTED, "via": "application"}
    )
    return row.id, True


async def withdraw_application_introduction(session: AsyncSession, intro_id: uuid.UUID) -> None:
    """The person withdrew the application that made this introduction before the
    company opened it: the introduction is withdrawn too (invisible, no fee)."""
    row = await session.get(Introduction, intro_id, with_for_update=True)
    if row is not None and row.withdrawn_at is None:
        await _withdraw(session, row, WITHDRAWN_APPLICATION)
