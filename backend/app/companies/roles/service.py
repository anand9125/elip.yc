"""Roles and shortlists: the functions the API, the task and other modules call.

A role starts as a ``draft`` built from free text. Publishing makes it a
``hosted`` job for the organization's company (B4), so the same engine
matches it, and queues a shortlist build. Every read of a shortlist checks
each person again through ``people.service.get_profile_for_company``: a
person who has since hidden their profile, blocked the employer or deleted
their account is left out without a word.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import Membership
from app.companies.models import (
    Organization,
    Role,
    Shortlist,
    ShortlistFeedback,
    ShortlistStatus,
    ShortlistVerdict,
)
from app.companies.roles import audit, intake
from app.companies.roles.privacy import company_safe, scrub
from app.companies.roles.schemas import (
    FeedbackIn,
    FeedbackView,
    RoleFields,
    RoleView,
    ShortlistEntry,
    ShortlistView,
    UpdateRole,
)
from app.contracts import (
    CompanyData,
    CompanyProfileView,
    JobData,
    JobOrigin,
    JobSourceKind,
    MatchRecord,
    MatchStatus,
    MatchTrigger,
    RoleStatus,
)
from app.core import quotas, userdata
from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.core.queue import enqueue

logger = logging.getLogger(__name__)

SHORTLIST_SIZE = 10
PUBLISHED = (RoleStatus.OPEN.value, RoleStatus.PAUSED.value)


# --- reading roles --------------------------------------------------------------------


def fields_of(role: Role) -> RoleFields:
    data = dict(role.structured_role or {})
    known = set(RoleFields.model_fields)
    return RoleFields.model_validate({k: v for k, v in data.items() if k in known})


def view_of(role: Role) -> RoleView:
    return RoleView(
        id=role.id,
        organization_id=role.organization_id,
        status=RoleStatus(role.status),
        description=role.raw_description,
        fields=fields_of(role),
        job_id=role.job_id,
        created_at=role.created_at,
        updated_at=role.updated_at,
    )


async def _view(session: AsyncSession, role: Role) -> RoleView:
    await session.flush()
    await session.refresh(role)
    return view_of(role)


async def get_role_row(session: AsyncSession, member: Membership, role_id: uuid.UUID) -> Role:
    """The role when it belongs to the member's organization; 404 otherwise."""
    role = await session.get(Role, role_id)
    if role is None or role.organization_id != member.organization_id:
        raise NotFoundError("No such role.")
    return role


async def role_organization(session: AsyncSession, role_id: uuid.UUID) -> uuid.UUID:
    """The organization a role belongs to, for the membership check; 404 when no role."""
    org = await session.scalar(select(Role.organization_id).where(Role.id == role_id))
    if org is None:
        raise NotFoundError("No such role.")
    return org


async def list_roles(session: AsyncSession, member: Membership) -> list[RoleView]:
    rows = await session.scalars(
        select(Role)
        .where(Role.organization_id == member.organization_id)
        .order_by(Role.created_at.desc(), Role.id)
    )
    return [view_of(r) for r in rows]


# --- writing roles --------------------------------------------------------------------


def _store_fields(role: Role, fields: RoleFields) -> None:
    role.structured_role = fields.model_dump(mode="json")
    role.title = fields.title


async def create_role(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, description: str,
    fields: RoleFields | None = None,
) -> RoleView:  # fmt: skip
    """Store the raw text and save a draft. The fields come from the caller when
    given (the guided setup); otherwise one ``fast`` call reads them from the text."""
    text = description.strip()
    if fields is None:
        fields = await intake.structure_role(text)
    role = Role(
        organization_id=member.organization_id,
        created_by=actor_id,
        raw_description=text,
        status=RoleStatus.DRAFT.value,
    )
    _store_fields(role, fields)
    session.add(role)
    await session.flush()
    await audit.write(session, actor_id, "role.created", role.id, after={"title": role.title})
    return await _view(session, role)


async def update_role(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID,
    change: UpdateRole,
) -> RoleView:  # fmt: skip
    """Edit the description and/or fields. A published role updates its job (new
    content hash) and an open one refreshes its shortlist when the job changed."""
    role = await get_role_row(session, member, role_id)
    if role.status == RoleStatus.CLOSED.value:
        raise ConflictError("A closed role cannot be edited.", code="role_closed")
    before = {"title": role.title, "fields": role.structured_role}
    if change.description is not None:
        role.raw_description = change.description.strip()
    if change.fields is not None:
        _store_fields(role, change.fields)
    await session.flush()
    if role.status in PUBLISHED and role.job_id is not None:
        from app.jobs import service as jobs_service

        old = (await jobs_service.get(session, role.job_id)).content_hash
        job = await jobs_service.update_hosted_job(
            session, role.job_id, await _job_data(session, role)
        )
        if role.status == RoleStatus.PAUSED.value:
            await jobs_service.close_hosted_job(session, role.job_id)
        elif job.content_hash != old:
            # L3: a changed open role rebuilds its shortlist, a paid run like a refresh.
            await quotas.spend(session, "shortlist_refresh", organization_id=member.organization_id)
            await start_shortlist(session, role, actor_id)
    await audit.write(
        session, actor_id, "role.updated", role.id, before=before,
        after={"title": role.title, "fields": role.structured_role},
    )  # fmt: skip
    return await _view(session, role)


async def _organization(session: AsyncSession, organization_id: uuid.UUID) -> Organization:
    from app.companies.orgs import service as orgs_service  # P3-S1

    return await orgs_service.get_organization(session, organization_id)


async def _job_data(session: AsyncSession, role: Role) -> JobData:
    fields = fields_of(role)
    if not fields.title:
        raise BadRequestError("Give the role a title before publishing.", code="role_no_title")
    org = await _organization(session, role.organization_id)
    return JobData(
        company=CompanyData(name=org.name, domain=org.domain, is_customer=True),
        source=JobSourceKind.HOSTED,
        title=fields.title,
        description=role.raw_description,
        locations=fields.locations,
        country_codes=fields.country_codes,
        work_mode=fields.work_mode,
        seniority=fields.seniority,
        employment_type=fields.employment_type,
        role_type=fields.role_type,
        salary_min=fields.salary_min,
        salary_max=fields.salary_max,
        salary_currency=fields.salary_currency,
        industry=fields.industry,
        skills=fields.skills,
        summary=fields.summary,
        origin=JobOrigin.HOSTED,
    )


async def _company_id(session: AsyncSession, org: Organization) -> uuid.UUID:
    """The ``companies`` row the organization's hosted jobs go under; made on first publish."""
    from app.jobs import service as jobs_service

    if org.company_id is None:
        org.company_id = await jobs_service.ensure_company(
            session, CompanyData(name=org.name, domain=org.domain, is_customer=True)
        )
        await session.flush()
    return org.company_id


async def publish_role(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID
) -> RoleView:
    """Draft or paused to open: write the hosted job and queue a shortlist build."""
    from app.jobs import service as jobs_service

    role = await get_role_row(session, member, role_id)
    if role.status == RoleStatus.CLOSED.value:
        raise ConflictError("A closed role cannot be published again.", code="role_closed")
    if role.status == RoleStatus.OPEN.value:
        return await _view(session, role)
    data = await _job_data(session, role)
    if role.job_id is None:
        org = await _organization(session, role.organization_id)
        job = await jobs_service.create_hosted_job(session, await _company_id(session, org), data)
        role.job_id = job.id
    else:
        await jobs_service.update_hosted_job(session, role.job_id, data)
    before = role.status
    role.status = RoleStatus.OPEN.value
    await session.flush()
    await jobs_service.public_slug(session, role.job_id)  # P3-S8: its public page exists once live
    await start_shortlist(session, role, actor_id)
    await audit.write(
        session, actor_id, "role.published", role.id, before={"status": before},
        after={"status": role.status, "job_id": str(role.job_id)},
    )  # fmt: skip
    return await _view(session, role)


async def _stop(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID,
    status: RoleStatus,
) -> RoleView:  # fmt: skip
    from app.jobs import service as jobs_service

    role = await get_role_row(session, member, role_id)
    if role.status == RoleStatus.CLOSED.value and status is RoleStatus.PAUSED:
        raise ConflictError("A closed role cannot be paused.", code="role_closed")
    if role.status == RoleStatus.DRAFT.value and status is RoleStatus.PAUSED:
        raise ConflictError("Only a published role can be paused.", code="role_not_published")
    before = role.status
    role.status = status.value
    if role.job_id is not None:
        await jobs_service.close_hosted_job(session, role.job_id)
    await session.flush()
    await audit.write(
        session, actor_id, f"role.{status.value}", role.id,
        before={"status": before}, after={"status": role.status},
    )  # fmt: skip
    return await _view(session, role)


async def pause_role(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID
) -> RoleView:
    """Open to paused. The job closes; publishing again reopens it."""
    return await _stop(session, member, actor_id, role_id, RoleStatus.PAUSED)


async def close_role(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID
) -> RoleView:
    """Any state to closed, for good. The job closes."""
    return await _stop(session, member, actor_id, role_id, RoleStatus.CLOSED)


# --- building a shortlist --------------------------------------------------------------


async def start_shortlist(
    session: AsyncSession, role: Role, actor_id: uuid.UUID | None
) -> uuid.UUID:
    """Create a ``queued`` shortlist row and queue its build in the caller's transaction."""
    from app.companies.roles.tasks import build_shortlist_task

    if role.status != RoleStatus.OPEN.value or role.job_id is None:
        raise ConflictError("Only an open role has a shortlist.", code="role_not_open")
    row = Shortlist(role_id=role.id, entries=[], status=ShortlistStatus.QUEUED.value)
    session.add(row)
    await session.flush()
    await enqueue(
        session, build_shortlist_task, lock=f"shortlist:role:{role.id}", shortlist_id=str(row.id)
    )
    await audit.write(session, actor_id, "shortlist.requested", role.id, after={"id": str(row.id)})
    return row.id


async def refresh_shortlist(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID
) -> uuid.UUID:
    return await start_shortlist(session, await get_role_row(session, member, role_id), actor_id)


def _norm_name(text: str | None) -> str:
    text = (text or "").lower()
    text = re.sub(r"\b(inc|llc|ltd|limited|pvt|private|corp|corporation|gmbh|co)\b\.?", " ", text)
    return re.sub(r"[^a-z0-9]+", "", text)


def _org_names(org: Organization) -> set[str]:
    names = {_norm_name(org.name)}
    if org.domain:
        names.add(_norm_name(org.domain.split(".")[0]))
    return {n for n in names if len(n) >= 2}


def works_at(view: CompanyProfileView, names: set[str]) -> bool:
    """True when the person's current employer is the organization."""
    current = {_norm_name(view.current_company)}
    current |= {_norm_name(e.company) for e in view.experiences if e.is_current}
    return bool(current & names)


async def _visible(
    session: AsyncSession, org: Organization, profile_id: uuid.UUID
) -> CompanyProfileView | None:
    """The company view, or None. ``get_profile_for_company`` already hides members of
    the organization (P3-S1 ``is_member_expr`` inside ``people.privacy.visible_to``)."""
    from app.people import service as people_service

    view = await people_service.get_profile_for_company(session, profile_id, org.id)
    if view is None or works_at(view, _org_names(org)):
        return None
    return view


def shortlisted(matches: list[MatchRecord]) -> list[MatchRecord]:
    """Kept matches, best first (the engine's order), not held back."""
    return [m for m in matches if m.status is MatchStatus.KEPT and not m.held_back]


async def build_shortlist(session: AsyncSession, shortlist_id: uuid.UUID) -> Shortlist | None:
    """Run the engine for the role's job and store the ordered kept matches.

    Idempotent: a finished shortlist is left as it is.
    """
    from app.matching import service as matching_service

    row = await session.get(Shortlist, shortlist_id)
    if row is None or row.status == ShortlistStatus.DONE.value:
        return row
    role = await session.get(Role, row.role_id)
    if role is None or role.job_id is None or role.status != RoleStatus.OPEN.value:
        row.status = ShortlistStatus.FAILED.value
        row.error = "The role is not open."
        row.finished_at = datetime.now(UTC)
        return row
    started = time.monotonic()
    result = await matching_service.run_for_job(session, role.job_id, MatchTrigger.ON_DEMAND)
    org = await _organization(session, role.organization_id)
    # P3-S8: people who declined this role (or let it lapse) stay off its list.
    from app.companies.intros import service as intros_service

    declined = await intros_service.excluded_profile_ids(session, role.id)
    entries: list[uuid.UUID] = []
    for match in shortlisted(result.matches):
        if match.profile_id in declined:
            continue
        if await _visible(session, org, match.profile_id) is None:
            continue
        entries.append(match.id)
        if len(entries) >= SHORTLIST_SIZE:
            break
    row.entries = entries
    row.run_id = result.run_id
    row.status = ShortlistStatus.DONE.value
    row.finished_at = datetime.now(UTC)
    row.error = None
    row.cost_usd = result.cost_usd
    row.duration_ms = int((time.monotonic() - started) * 1000)
    row.counts = result.counts.model_dump(mode="json")
    await session.flush()
    # P3-S6: each person's explanation for the company, written in the same task.
    from app.companies.explain import service as explain_service

    await explain_service.build_for_shortlist(session, role.id, entries)
    await audit.write(
        session, None, "shortlist.built", role.id,
        after={"id": str(row.id), "entries": len(entries), "run_id": str(result.run_id)},
    )  # fmt: skip
    return row


# --- reading a shortlist ---------------------------------------------------------------


async def get_shortlist(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID
) -> ShortlistView:
    """The newest shortlist of the role, each person checked again right now."""
    from app.companies.explain import service as explain_service  # P3-S6
    from app.companies.explain.build import FALLBACK_HEADLINE  # P3-S6
    from app.jobs import service as jobs_service
    from app.matching import service as matching_service
    from app.people import service as people_service

    role = await get_role_row(session, member, role_id)
    row = await session.scalar(
        select(Shortlist)
        .where(Shortlist.role_id == role.id)
        .order_by(Shortlist.created_at.desc(), Shortlist.id.desc())
        .limit(1)
    )
    if row is None:
        return ShortlistView(role_id=role.id, shortlist_id=None, status="none")
    # While a refresh runs, show the last finished list.
    shown = row
    if row.status != ShortlistStatus.DONE.value:
        done = await session.scalar(
            select(Shortlist)
            .where(Shortlist.role_id == role.id, Shortlist.status == ShortlistStatus.DONE.value)
            .order_by(Shortlist.created_at.desc(), Shortlist.id.desc())
            .limit(1)
        )
        shown = done or row
    org = await _organization(session, role.organization_id)
    job_text = ""
    if role.job_id is not None:
        job = await jobs_service.get(session, role.job_id)
        job_text = f"{job.title}\n{job.description}\n{job.salary_min} {job.salary_max}"
    feedback = {
        f.profile_id: f
        for f in await session.scalars(
            select(ShortlistFeedback).where(ShortlistFeedback.role_id == role.id)
        )
    }
    from app.companies.intros import service as intros_service  # P3-S8

    declined = await intros_service.excluded_profile_ids(session, role.id)
    entries: list[ShortlistEntry] = []
    for match_id in shown.entries or []:
        try:
            match = await matching_service.get_match(session, match_id)
        except NotFoundError:
            continue
        if match.job_id != role.job_id or match.status is not MatchStatus.KEPT:
            continue
        if match.profile_id in declined:
            continue
        view = await _visible(session, org, match.profile_id)
        if view is None:
            continue
        fb = feedback.get(match.profile_id)
        # P3-S6 (B43): the company reads its own explanation, never the judge's text;
        # the guard below stays as a second line of defence.
        explained = await explain_service.explanation_for(
            session, role, match.profile_id, match_id=match.id, view=view
        )
        safe = company_safe(
            headline_reason=explained.headline if explained else FALLBACK_HEADLINE,
            reasons=[r.text for r in explained.reasons] if explained else [],
            gaps=[],
            to_check=[c.text for c in explained.to_check] if explained else [],
            appeal=explained.appeal_text() if explained else None,
            preferences=await people_service.list_active_preferences(session, match.profile_id),
            blocked_domains=await people_service.list_blocked_domains(session, match.profile_id),
            job_text=job_text,
        )
        entries.append(
            ShortlistEntry(
                profile=view,
                match_id=match.id,
                label=match.label,
                **safe,
                feedback=ShortlistVerdict(fb.verdict) if fb else None,
                feedback_reason=fb.reason if fb else None,
                explanation=explained,  # P3-S6
            )
        )
    for entry in entries:
        await audit.write(
            session, actor_id, "shortlist.viewed", entry.profile.id,
            entity_type="profiles", after={"role_id": str(role.id)},
        )  # fmt: skip
    out = ShortlistView(
        role_id=role.id,
        shortlist_id=row.id,
        status=ShortlistStatus(row.status),
        created_at=row.created_at,
        finished_at=shown.finished_at,
        error=row.error,
        entries=entries,
    )
    return ShortlistView.model_validate(scrub(out.model_dump(mode="json")))


async def record_feedback(
    session: AsyncSession, member: Membership, actor_id: uuid.UUID, role_id: uuid.UUID,
    profile_id: uuid.UUID, body: FeedbackIn,
) -> FeedbackView:  # fmt: skip
    """ "Interested" or "not a fit", with a reason, for a person on the role's shortlist.
    Stored for the company; never shown to the person."""
    view = await get_shortlist(session, member, actor_id, role_id)
    entry = next((e for e in view.entries if e.profile.id == profile_id), None)
    if entry is None:
        raise NotFoundError("That person is not on this shortlist.")
    row = await session.scalar(
        select(ShortlistFeedback).where(
            ShortlistFeedback.role_id == role_id, ShortlistFeedback.profile_id == profile_id
        )
    )
    if row is None:
        row = ShortlistFeedback(role_id=role_id, profile_id=profile_id)
        session.add(row)
    row.match_id = entry.match_id
    row.created_by = actor_id
    row.verdict = body.verdict.value
    row.reason = (body.reason or "").strip() or None
    await session.flush()
    await audit.write(
        session, actor_id, "shortlist.feedback", row.id, entity_type="shortlist_feedback",
        after={"role_id": str(role_id), "verdict": row.verdict},
    )  # fmt: skip
    return FeedbackView(
        role_id=role_id, profile_id=profile_id, verdict=body.verdict, reason=row.reason
    )


# --- export and delete (B37) ----------------------------------------------------------


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Shortlist feedback about the person (without which member wrote it)."""
    from app.people import service as people_service

    pids = await people_service.profile_ids_for_user(session, user_id)
    return {
        "shortlist_feedback": await userdata.rows(
            session,
            select(ShortlistFeedback).where(ShortlistFeedback.profile_id.in_(pids)),
            skip={"created_by"},
        )
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Delete feedback about the person; feedback they wrote as a member loses its author."""
    from app.people import service as people_service

    out = userdata.Deletion()
    pids = await people_service.profile_ids_for_user(session, user_id)
    if pids:
        ids = select(ShortlistFeedback.id).where(ShortlistFeedback.profile_id.in_(pids))
        out.entity_ids += list(await session.scalars(ids))
        await session.execute(
            delete(ShortlistFeedback).where(ShortlistFeedback.profile_id.in_(pids))
        )
    await session.execute(
        update(ShortlistFeedback)
        .where(ShortlistFeedback.created_by == user_id)
        .values(created_by=None)
    )
    return out
