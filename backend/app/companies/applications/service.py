"""Applications to hosted roles (P3-S4).

A signed-in candidate applies to an open hosted role with an approved tailored
resume for that job, or with their primary resume as it is. Applying is the
person's consent to share that file and their contact details with that
organization for that role, so it counts as an accepted introduction for the
fee rules. The company lists, opens (which the person is told about), downloads
and sets a status. Withdrawing is possible until the company opens it.

Functions take the caller's session and never commit. Those that send email
return the messages; the caller sends them after its commit.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import Text, Uuid, column, select, table
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import Membership, get_membership
from app.companies.applications import audit, emails
from app.companies.applications.models import (
    ApplicationState,
    ResumeSource,
    ReviewStatus,
    RoleApplication,
)
from app.companies.applications.schemas import (
    ApplyOptions,
    CandidateApplication,
    CompanyApplication,
    CompanyApplicationList,
    PublicPage,
    ResumeOption,
)
from app.companies.intros import service as intros
from app.companies.intros.gate import contact_details
from app.companies.models import Organization, OrgMember, Role, Shortlist
from app.contracts import ProfileRecord
from app.contracts.enums import RoleStatus, TailoredResumeStatus
from app.core import userdata, users
from app.core.email import EmailMessage
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.files import get_file_store
from app.delivery import service as delivery_service
from app.delivery.tailoring import service as tailoring
from app.jobs import service as jobs_service
from app.matching import service as matching_service
from app.people import service as people_service

SUBMITTED = ApplicationState.SUBMITTED.value
WITHDRAWN = ApplicationState.WITHDRAWN.value

# The primary resume's stored file. ``people.service`` has no function that
# returns it (see Change requests), so it is read through a table construct.
_resumes = table("resumes", column("id", Uuid), column("file_key", Text))


def _now() -> datetime:
    return datetime.now(UTC)


def _title(role: Role) -> str:
    if role.title:
        return role.title
    return str((role.structured_role or {}).get("title") or "open")


async def _org(session: AsyncSession, org_id: uuid.UUID) -> Organization:
    org = await session.get(Organization, org_id)
    assert org is not None
    return org


async def _role_for_job(session: AsyncSession, job_id: uuid.UUID) -> Role | None:
    return await session.scalar(
        select(Role).where(Role.job_id == job_id).order_by(Role.created_at).limit(1)
    )


async def send_all(messages: list[EmailMessage]) -> int:
    return await intros.send_all(messages)


# --- the public page's view of a role ----------------------------------------------


async def role_info_for_job(session: AsyncSession, job_id: uuid.UUID) -> Any:
    """For ``jobs.public``: the role's status and the organization's public profile."""
    from app.jobs.public import RoleInfo

    role = await _role_for_job(session, job_id)
    if role is None:
        return None
    org = await _org(session, role.organization_id)
    return RoleInfo(
        status=role.status,
        organization_name=org.name,
        organization_description=org.description,
        organization_domain=(org.domain or None),
    )


async def public_page(session: AsyncSession, member: Membership, role_id: uuid.UUID) -> PublicPage:
    """The public page of a published role (made on first ask). 409 before publishing."""
    from app.jobs import public

    role = await _member_role(session, member, role_id)
    if role.job_id is None:
        raise ConflictError("Publish the role first.", code="not_published")
    slug = await jobs_service.public_slug(session, role.job_id)
    return PublicPage(
        role_id=role.id,
        job_id=role.job_id,
        slug=slug,
        path=public.page_path(slug),
        url=public.page_url(slug),
        api_path=f"/api/public/jobs/{slug}",
    )


# --- candidate side -----------------------------------------------------------------


def _can_withdraw(row: RoleApplication) -> bool:
    return row.state == SUBMITTED and row.opened_at is None


async def _candidate_view(session: AsyncSession, row: RoleApplication) -> CandidateApplication:
    role = await session.get(Role, row.role_id)
    assert role is not None
    org = await _org(session, row.organization_id)
    slugs = await jobs_service.public_slugs(session, [row.job_id])
    return CandidateApplication(
        id=row.id,
        job_id=row.job_id,
        role_id=row.role_id,
        role_title=_title(role),
        company=org.name,
        slug=slugs.get(row.job_id) if role.status == RoleStatus.OPEN.value else None,
        state=row.state,
        review_status=row.review_status,
        resume_source=row.resume_source,
        tailored_resume_id=row.tailored_resume_id,
        file_name=row.file_name,
        consent_text=row.consent_text,
        submitted_at=row.submitted_at,
        opened_at=row.opened_at,
        review_status_at=row.review_status_at,
        withdrawn_at=row.withdrawn_at,
        can_withdraw=_can_withdraw(row),
    )


async def _my_profile(session: AsyncSession, user_id: uuid.UUID) -> ProfileRecord | None:
    return await people_service.get_profile_for_user(session, user_id)


def _blocks(domain: str | None, blocked: list[str]) -> bool:
    domain = (domain or "").lower()
    return bool(domain) and any(domain == b or domain.endswith("." + b) for b in blocked)


async def _approved_tailored(
    session: AsyncSession, profile_id: uuid.UUID, job_id: uuid.UUID
) -> list[ResumeOption]:
    out = []
    for item in await tailoring.list_for_profile(session, profile_id):
        if item.job_id == job_id and item.status == TailoredResumeStatus.APPROVED:
            out.append(ResumeOption(id=item.id, decided_at=item.updated_at))
    return out


async def _existing(
    session: AsyncSession, profile_id: uuid.UUID, job_id: uuid.UUID, lock: bool = False
) -> RoleApplication | None:
    stmt = select(RoleApplication).where(
        RoleApplication.profile_id == profile_id, RoleApplication.job_id == job_id
    )
    if lock:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


class _Refusal(Exception):
    def __init__(self, error: Exception, reason: str) -> None:
        self.error = error
        self.reason = reason


async def _check(
    session: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID
) -> tuple[Role, Organization, ProfileRecord | None]:
    """The role and organization behind a job; raises ``_Refusal`` when the
    person may not apply (the profile is returned, or None for no profile)."""
    role = await _role_for_job(session, job_id)
    if role is None:
        raise NotFoundError("No such job to apply to.", code="not_hosted")
    org = await _org(session, role.organization_id)
    record = await _my_profile(session, user_id)
    job = await jobs_service.get(session, job_id)
    if role.status != RoleStatus.OPEN.value or not job.is_open:
        raise _Refusal(
            ConflictError("This job is no longer taking applications.", code="role_not_open"),
            "role_not_open",
        )
    membership = await get_membership(session, user_id)
    if membership is not None and membership.organization_id == org.id:
        raise _Refusal(
            ForbiddenError(
                "You cannot apply to a role at your own organization.", code="own_organization"
            ),
            "own_organization",
        )
    if record is None:
        raise _Refusal(
            ConflictError("Add your resume before applying.", code="no_profile"), "no_profile"
        )
    if _blocks(org.domain, await people_service.list_blocked_domains(session, record.id)):
        raise _Refusal(
            ForbiddenError(
                f"You have hidden your profile from {org.name}, so you cannot apply to it. "
                "Remove the block in Settings first.",
                code="employer_blocked",
            ),
            "employer_blocked",
        )
    return role, org, record


async def apply_options(
    session: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID
) -> ApplyOptions:
    """Everything the web shows before the person clicks Apply."""
    role = await _role_for_job(session, job_id)
    if role is None:
        raise NotFoundError("No such job to apply to.", code="not_hosted")
    org = await _org(session, role.organization_id)
    out = ApplyOptions(
        job_id=job_id,
        role_id=role.id,
        role_title=_title(role),
        company=org.name,
        consent_text=emails.consent_text(org.name, _title(role)),
        can_apply=True,
    )
    try:
        _, _, record = await _check(session, user_id, job_id)
    except _Refusal as refusal:
        out.can_apply = False
        out.reason = refusal.reason
        out.message = str(getattr(refusal.error, "message", refusal.error))
        record = await _my_profile(session, user_id)
    if record is not None:
        primary = await people_service.get_primary_resume(session, record.id)
        if primary is not None:
            out.primary_resume = ResumeOption(id=primary.id, file_name=primary.file_name)
        out.tailored_resumes = await _approved_tailored(session, record.id, job_id)
        existing = await _existing(session, record.id, job_id)
        if existing is not None:
            out.application = await _candidate_view(session, existing)
            if existing.state == SUBMITTED and out.can_apply:
                out.can_apply, out.reason = False, "already_applied"
                out.message = "You have already applied to this job."
        if out.can_apply and out.primary_resume is None and not out.tailored_resumes:
            out.can_apply, out.reason = False, "no_resume"
            out.message = "Add your resume before applying."
    return out


def _suffix(name: str | None, content_type: str | None) -> str:
    suffix = PurePosixPath(name or "").suffix.lower()
    if suffix in (".pdf", ".docx", ".doc", ".txt", ".rtf", ".odt"):
        return suffix
    return ".pdf" if content_type in (None, "application/pdf") else ".bin"


async def _resume_bytes(
    session: AsyncSession, record: ProfileRecord, job_id: uuid.UUID, tailored_id: uuid.UUID | None
) -> tuple[str, bytes, str | None, str]:
    """(source, bytes, file name, content type) of the resume the person chose."""
    if tailored_id is not None:
        try:
            draft = await tailoring.get(session, tailored_id)
        except NotFoundError:
            raise NotFoundError("No such tailored resume.") from None
        if draft.profile_id != record.id:
            raise NotFoundError("No such tailored resume.")
        if draft.job_id != job_id:
            raise ConflictError(
                "This tailored resume was made for another job.", code="resume_other_job"
            )
        if draft.status != TailoredResumeStatus.APPROVED:
            raise ConflictError(
                "Approve the tailored resume before applying with it.", code="resume_not_approved"
            )
        data = await tailoring.get_file(session, tailored_id)
        return ResumeSource.TAILORED.value, data, "resume-tailored.pdf", "application/pdf"
    primary = await people_service.get_primary_resume(session, record.id)
    if primary is None:
        raise ConflictError("Add your resume before applying.", code="no_resume")
    key = await session.scalar(select(_resumes.c.file_key).where(_resumes.c.id == primary.id))
    if not key:
        raise ConflictError("Your resume file is missing. Upload it again.", code="no_resume")
    data = await get_file_store().get(key)
    name = primary.file_name or "resume.pdf"
    content_type = "application/pdf" if name.lower().endswith(".pdf") else None
    return ResumeSource.PRIMARY.value, data, name, content_type or "application/octet-stream"


def file_key_for(profile_id: uuid.UUID, application_id: uuid.UUID, suffix: str) -> str:
    return f"applications/{profile_id}/{application_id}{suffix}"


async def _member_ids(session: AsyncSession, org_id: uuid.UUID) -> list[uuid.UUID]:
    return list(
        await session.scalars(select(OrgMember.user_id).where(OrgMember.organization_id == org_id))
    )


async def apply(
    session: AsyncSession,
    user_id: uuid.UUID,
    job_id: uuid.UUID,
    tailored_resume_id: uuid.UUID | None,
) -> tuple[CandidateApplication, list[EmailMessage]]:
    """Apply to a hosted job. Raises the refusal's error when the person may not."""
    try:
        role, org, record = await _check(session, user_id, job_id)
    except _Refusal as refusal:
        raise refusal.error from None
    assert record is not None
    existing = await _existing(session, record.id, job_id, lock=True)
    if existing is not None and existing.state == SUBMITTED:
        raise ConflictError("You have already applied to this job.", code="already_applied")
    source, data, file_name, content_type = await _resume_bytes(
        session, record, job_id, tailored_resume_id
    )
    now = _now()
    title = _title(role)
    row = existing or RoleApplication(
        role_id=role.id, organization_id=org.id, job_id=job_id, profile_id=record.id
    )
    row.state = SUBMITTED
    row.review_status = ReviewStatus.NEW.value
    row.resume_source = source
    row.tailored_resume_id = tailored_resume_id
    row.consent_text = emails.consent_text(org.name, title)
    row.submitted_at = now
    row.opened_at = row.opened_by = row.withdrawn_at = row.withdrawn_reason = None
    row.review_status_at = row.review_status_by = None
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        raise ConflictError(
            "You have already applied to this job.", code="already_applied"
        ) from None
    old_key = row.file_key
    row.file_key = file_key_for(record.id, row.id, _suffix(file_name, content_type))
    row.file_name, row.content_type = file_name, content_type
    store = get_file_store()
    await store.put(row.file_key, data, content_type=content_type)
    if old_key and old_key != row.file_key:
        await store.delete(old_key)

    intro_id, made = await intros.introduce_by_application(session, role.id, record.id, now)
    row.introduction_id, row.made_introduction = intro_id, made
    await session.flush()
    await audit.record(
        session,
        "application.submitted",
        row.id,
        user_id,
        {"role_id": str(role.id), "resume": source},
    )

    m = emails.Mail(application_id=str(row.id), company=org.name, role_title=title)
    await delivery_service.notify(
        session,
        user_id,
        "application_sent",
        {
            "application_id": str(row.id),
            "company": org.name,
            "role_title": title,
            "message": f"Your application to {org.name} was sent",
        },
    )
    out: list[EmailMessage] = []
    to = await users.get_user_email(session, user_id)
    if to:
        out.append(emails.sent_to_person(m, to, record.contact.full_name))
    for member in await _member_ids(session, org.id):
        await delivery_service.notify(
            session,
            member,
            "application_received",
            {
                "application_id": str(row.id),
                "role_id": str(role.id),
                "role_title": title,
                "message": f"New application for {title}",
            },
        )
        email = await users.get_user_email(session, member)
        if email:
            out.append(emails.received_to_member(m, email, str(role.id)))
    return await _candidate_view(session, row), out


async def _mine(
    session: AsyncSession, user_id: uuid.UUID, application_id: uuid.UUID, lock: bool = False
) -> RoleApplication:
    record = await _my_profile(session, user_id)
    stmt = select(RoleApplication).where(RoleApplication.id == application_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await session.scalar(stmt)
    if row is None or record is None or row.profile_id != record.id:
        raise NotFoundError("No such application.")
    return row


async def list_mine(session: AsyncSession, user_id: uuid.UUID) -> list[CandidateApplication]:
    record = await _my_profile(session, user_id)
    if record is None:
        return []
    rows = await session.scalars(
        select(RoleApplication)
        .where(RoleApplication.profile_id == record.id)
        .order_by(RoleApplication.submitted_at.desc(), RoleApplication.id.desc())
    )
    return [await _candidate_view(session, row) for row in rows.all()]


async def get_mine(
    session: AsyncSession, user_id: uuid.UUID, application_id: uuid.UUID
) -> CandidateApplication:
    return await _candidate_view(session, await _mine(session, user_id, application_id))


async def withdraw(
    session: AsyncSession, user_id: uuid.UUID, application_id: uuid.UUID
) -> CandidateApplication:
    """Possible until the company opens it; the shared file is removed."""
    row = await _mine(session, user_id, application_id, lock=True)
    if row.state != SUBMITTED:
        raise ConflictError("This application is already withdrawn.", code="already_withdrawn")
    if row.opened_at is not None:
        raise ConflictError(
            "The company has opened this application, so it can no longer be withdrawn.",
            code="already_opened",
        )
    await _withdraw_row(session, row, "person")
    await audit.record(session, "application.withdrawn", row.id, user_id, {"reason": "person"})
    return await _candidate_view(session, row)


async def _withdraw_row(session: AsyncSession, row: RoleApplication, reason: str) -> str | None:
    """Mark withdrawn, undo an introduction it made, forget the file. Returns
    the file key to delete (deleted here unless the caller defers it)."""
    if row.made_introduction and row.introduction_id is not None:
        await intros.withdraw_application_introduction(session, row.introduction_id)
    key = row.file_key
    row.state = WITHDRAWN
    row.withdrawn_at = _now()
    row.withdrawn_reason = reason
    row.file_key = None
    await session.flush()
    if key and reason == "person":
        await get_file_store().delete(key)
    return key


# --- company side -------------------------------------------------------------------


async def _member_role(session: AsyncSession, member: Membership, role_id: uuid.UUID) -> Role:
    role = await session.get(Role, role_id)
    if role is None or role.organization_id != member.organization_id:
        raise NotFoundError("No such role.")
    return role


async def _member_application(
    session: AsyncSession, member: Membership, application_id: uuid.UUID, lock: bool = False
) -> RoleApplication:
    stmt = select(RoleApplication).where(RoleApplication.id == application_id)
    if lock:
        stmt = stmt.with_for_update()
    row = await session.scalar(stmt)
    if (
        row is None
        or row.organization_id != member.organization_id
        or row.state != SUBMITTED
        or row.profile_id is None
    ):
        raise NotFoundError("No such application.")
    return row


async def _shortlisted(session: AsyncSession, role_id: uuid.UUID) -> set[uuid.UUID]:
    entries = await session.scalar(
        select(Shortlist.entries)
        .where(Shortlist.role_id == role_id)
        .order_by(Shortlist.created_at.desc(), Shortlist.id.desc())
        .limit(1)
    )
    out: set[uuid.UUID] = set()
    for match_id in entries or []:
        try:
            out.add((await matching_service.get_match(session, match_id)).profile_id)
        except NotFoundError:
            continue
    return out


async def _company_view(
    session: AsyncSession, row: RoleApplication, shortlisted: set[uuid.UUID], opened: bool
) -> CompanyApplication:
    assert row.profile_id is not None
    contact = await contact_details(session, row.profile_id)
    profile = await people_service.get_profile_for_company(
        session, row.profile_id, row.organization_id
    )
    return CompanyApplication(
        id=row.id,
        role_id=row.role_id,
        job_id=row.job_id,
        profile_id=row.profile_id,
        name=contact.name,
        review_status=row.review_status,
        applied_directly=row.profile_id not in shortlisted,
        submitted_at=row.submitted_at,
        opened_at=row.opened_at,
        review_status_at=row.review_status_at,
        resume_source=row.resume_source,
        file_name=row.file_name,
        profile=profile,
        contact=contact if opened else None,
        resume_url=f"/api/companies/applications/{row.id}/resume" if opened else None,
    )


async def list_for_role(
    session: AsyncSession, member: Membership, role_id: uuid.UUID
) -> CompanyApplicationList:
    role = await _member_role(session, member, role_id)
    rows = await session.scalars(
        select(RoleApplication)
        .where(
            RoleApplication.role_id == role.id,
            RoleApplication.state == SUBMITTED,
            RoleApplication.profile_id.is_not(None),
        )
        .order_by(RoleApplication.submitted_at.desc(), RoleApplication.id.desc())
    )
    shortlisted = await _shortlisted(session, role.id)
    items = [await _company_view(session, r, shortlisted, opened=False) for r in rows.all()]
    return CompanyApplicationList(role_id=role.id, items=items)


async def _tell_person(
    session: AsyncSession, row: RoleApplication, kind: str, message: str, status: str | None
) -> list[EmailMessage]:
    assert row.profile_id is not None
    record = await people_service.get_profile(session, row.profile_id)
    role = await session.get(Role, row.role_id)
    assert role is not None
    org = await _org(session, row.organization_id)
    payload: dict[str, Any] = {
        "application_id": str(row.id),
        "company": org.name,
        "role_title": _title(role),
        "message": message,
    }
    if status:
        payload["status"] = status
    await delivery_service.notify(session, record.user_id, kind, payload)
    to = await users.get_user_email(session, record.user_id)
    if not to:
        return []
    m = emails.Mail(application_id=str(row.id), company=org.name, role_title=_title(role))
    if status:
        return [emails.status_to_person(m, to, record.contact.full_name, status)]
    return [emails.opened_to_person(m, to, record.contact.full_name)]


async def _tell_members(
    session: AsyncSession, row: RoleApplication, actor: uuid.UUID, kind: str, message: str
) -> None:
    for member_id in await _member_ids(session, row.organization_id):
        if member_id == actor:
            continue
        await delivery_service.notify(
            session,
            member_id,
            kind,
            {
                "application_id": str(row.id),
                "role_id": str(row.role_id),
                "review_status": row.review_status,
                "message": message,
            },
        )


async def open_application(
    session: AsyncSession, member: Membership, application_id: uuid.UUID
) -> tuple[CompanyApplication, list[EmailMessage]]:
    """Read one application in full. The first read records "opened" and tells
    the person their application was seen."""
    row = await _member_application(session, member, application_id, lock=True)
    out: list[EmailMessage] = []
    if row.opened_at is None:
        row.opened_at = _now()
        row.opened_by = member.user_id
        await session.flush()
        await audit.record(session, "application.opened", row.id, member.user_id)
        role = await session.get(Role, row.role_id)
        org = await _org(session, row.organization_id)
        assert role is not None
        out = await _tell_person(
            session, row, "application_opened", f"{org.name} opened your application", None
        )
        await _tell_members(
            session,
            row,
            member.user_id,
            "application_opened",
            f"An application for {_title(role)} was opened",
        )
    await audit.record(session, "application.contact_read", row.id, member.user_id)
    view = await _company_view(session, row, await _shortlisted(session, row.role_id), opened=True)
    return view, out


async def resume_file(
    session: AsyncSession, member: Membership, application_id: uuid.UUID
) -> tuple[bytes, str, str]:
    """(bytes, file name, content type) of the resume the person sent. Opening
    the application first is not required: downloading also opens it."""
    row = await _member_application(session, member, application_id)
    if not row.file_key:
        raise NotFoundError("The resume is no longer available.")
    data = await get_file_store().get(row.file_key)
    await audit.record(session, "application.resume_downloaded", row.id, member.user_id)
    return data, row.file_name or "resume.pdf", row.content_type or "application/octet-stream"


async def set_status(
    session: AsyncSession, member: Membership, application_id: uuid.UUID, status: str
) -> tuple[CompanyApplication, list[EmailMessage]]:
    row = await _member_application(session, member, application_id, lock=True)
    out: list[EmailMessage] = []
    if row.opened_at is None:  # deciding on it means it was seen
        _, out = await open_application(session, member, application_id)
    if row.review_status != status:
        before = row.review_status
        row.review_status = status
        row.review_status_at = _now()
        row.review_status_by = member.user_id
        await session.flush()
        await audit.record(
            session,
            "application.status_changed",
            row.id,
            member.user_id,
            {"from": before, "to": status},
        )
        org = await _org(session, row.organization_id)
        out += await _tell_person(
            session, row, "application_status", f"An update from {org.name}", status
        )
        await _tell_members(
            session,
            row,
            member.user_id,
            "application_status",
            f"An application was marked {status}",
        )
    view = await _company_view(session, row, await _shortlisted(session, row.role_id), opened=True)
    return view, out


# --- export and delete (B37) --------------------------------------------------------


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """The person's applications to hosted roles (what they sent and what happened)."""
    pids = await people_service.profile_ids_for_user(session, user_id)
    rows: list[dict[str, Any]] = []
    if pids:
        rows = await userdata.rows(
            session,
            select(RoleApplication)
            .where(RoleApplication.profile_id.in_(pids))
            .order_by(RoleApplication.created_at),
            skip={"opened_by", "review_status_by"},
        )
    return {"role_applications": rows}


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Withdraw the person's open applications, unlink every application from
    them and remove the shared files. The company keeps only that an
    application existed and was withdrawn (it no longer lists it)."""
    out = userdata.Deletion()
    pids = await people_service.profile_ids_for_user(session, user_id)
    if not pids:
        return out
    rows = (
        await session.scalars(
            select(RoleApplication).where(RoleApplication.profile_id.in_(pids)).with_for_update()
        )
    ).all()
    for row in rows:
        out.entity_ids.append(row.id)
        if row.state == SUBMITTED:
            if row.opened_at is not None:
                row.made_introduction = False  # an opened application stays an introduction
            key = await _withdraw_row(session, row, "deleted")
        else:
            key = row.file_key
        if key:
            out.files.append(key)
        row.file_key = row.file_name = None
        row.profile_id = None
        row.tailored_resume_id = None
        row.withdrawn_reason = "deleted"
    await session.flush()
    out.folders += [f"applications/{pid}" for pid in pids]
    return out


async def applied_job_ids(session: AsyncSession, profile_id: uuid.UUID) -> set[uuid.UUID]:
    """Hosted jobs the person has a submitted application to (for delivery's
    ``applied`` flag on tailored resumes)."""
    return set(
        await session.scalars(
            select(RoleApplication.job_id).where(
                RoleApplication.profile_id == profile_id, RoleApplication.state == SUBMITTED
            )
        )
    )
