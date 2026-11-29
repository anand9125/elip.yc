"""Hires and fees: report, invoice, pay, refund, prior-contact claims, the ledger.

The rules are the published terms (``00-context.md``, "Money"); every number is
a field of :class:`app.companies.hires.terms.HireTerms`.

States of a hire:

- ``reported``: transient; a fee-carrying hire is invoiced in the same transaction.
- ``invoiced``: an invoice exists and is unpaid.
- ``paid``: an admin marked it paid. No payment processor is integrated; payment
  happens outside the system (bank transfer) and an admin records it.
- ``refunded``: an admin approved an eligible refund request.
- ``waived_prior_contact``: an accepted prior-contact claim covers the person.
- ``void``: an admin voided it, or no introduction carried a fee (the 12-month rule).

Every money event appends one ``hire_ledger`` row; rows are never changed.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import Membership
from app.companies.hires import terms as t
from app.companies.hires.models import (
    HireInvoice,
    HireLedgerEntry,
    HireRefundRequest,
    InvoiceSequence,
    PriorContactClaim,
)
from app.companies.intros import service as intros_service
from app.companies.models import Hire, Introduction, Organization, Role
from app.contracts.enums import HireStatus, OrgMemberRole
from app.core import audit as core_audit
from app.core import userdata
from app.core.email import EmailMessage
from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.files import get_file_store
from app.core.ids import uuid7
from app.core.users import get_user_email

_CURRENCY = re.compile(r"^[A-Z]{3}$")

REPORTED = HireStatus.REPORTED.value
INVOICED = HireStatus.INVOICED.value
PAID = HireStatus.PAID.value
REFUNDED = HireStatus.REFUNDED.value
WAIVED = HireStatus.WAIVED_PRIOR_CONTACT.value
VOID = HireStatus.VOID.value

# Ledger kinds. The billed balance sums every kind except ``paid``.
FEE_RAISED, LEDGER_PAID, LEDGER_REFUNDED, LEDGER_WAIVED, LEDGER_VOIDED = (
    "fee_raised",
    "paid",
    "refunded",
    "waived",
    "voided",
)
CLAIM_KINDS = frozenset({"applied", "role_discussed"})
MAX_EVIDENCE_BYTES = 5 * 1024 * 1024


def today() -> date:
    """The current date (UTC). Tests replace this to control the clock."""
    return datetime.now(UTC).date()


def _now() -> datetime:
    return datetime.now(UTC)


async def audit(
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    after: dict[str, Any] | None = None,
) -> None:
    await core_audit.record(
        session,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        after=after,
    )


async def _ledger(session: AsyncSession, hire: Hire, kind: str, amount: int, note: str) -> None:
    assert hire.organization_id is not None
    session.add(
        HireLedgerEntry(
            organization_id=hire.organization_id,
            hire_id=hire.id,
            kind=kind,
            amount=amount,
            currency=hire.currency,
            occurred_on=today(),
            note=note,
        )
    )
    await session.flush()


def introduced_on(intro: Introduction) -> date:
    """The day of the introduction: when the person accepted it (P3-S3 sets
    ``decided_at`` on accept)."""
    return (intro.decided_at or intro.created_at).date()


# --- reading ---------------------------------------------------------------------------


async def _org_intro(
    session: AsyncSession, organization_id: uuid.UUID, introduction_id: uuid.UUID
) -> tuple[Introduction, Role]:
    found = (
        await session.execute(
            select(Introduction, Role)
            .join(Role, Role.id == Introduction.role_id)
            .where(Introduction.id == introduction_id, Role.organization_id == organization_id)
        )
    ).first()
    if found is None:
        raise NotFoundError("No such introduction.")
    await intros_service.refresh(session, found[0])  # P3-S3: lapse an overdue request
    return found[0], found[1]


async def get_hire(
    session: AsyncSession, hire_id: uuid.UUID, organization_id: uuid.UUID | None = None
) -> Hire:
    """A hire, only inside ``organization_id`` when given (404 otherwise)."""
    hire = await session.get(Hire, hire_id)
    if hire is None or (organization_id is not None and hire.organization_id != organization_id):
        raise NotFoundError("No such hire.")
    return hire


async def list_hires(
    session: AsyncSession, organization_id: uuid.UUID | None = None, status: str | None = None
) -> list[Hire]:
    stmt = select(Hire).order_by(Hire.created_at.desc(), Hire.id)
    if organization_id is not None:
        stmt = stmt.where(Hire.organization_id == organization_id)
    if status is not None:
        stmt = stmt.where(Hire.status == status)
    return list((await session.scalars(stmt)).all())


async def get_invoice(session: AsyncSession, hire_id: uuid.UUID) -> HireInvoice | None:
    return await session.scalar(select(HireInvoice).where(HireInvoice.hire_id == hire_id))


async def candidate_name(session: AsyncSession, hire: Hire) -> str | None:
    """The hired person's name, or None once their account is deleted (B39)."""
    if hire.introduction_id is None:
        return None
    from app.people import service as people_service

    profile_id = await session.scalar(
        select(Introduction.profile_id).where(Introduction.id == hire.introduction_id)
    )
    if profile_id is None:
        return None
    try:
        return (await people_service.get_profile(session, profile_id)).contact.full_name
    except NotFoundError:
        return None


@dataclass(frozen=True)
class Balance:
    """Per currency. ``billed`` = fees raised minus refunds, waivers and voids;
    ``outstanding`` = billed minus paid (negative: money owed back)."""

    currency: str
    billed: int
    paid: int

    @property
    def outstanding(self) -> int:
        return self.billed - self.paid


async def balance(session: AsyncSession, organization_id: uuid.UUID) -> list[Balance]:
    rows = (
        await session.execute(
            select(HireLedgerEntry.currency, HireLedgerEntry.kind, func.sum(HireLedgerEntry.amount))
            .where(HireLedgerEntry.organization_id == organization_id)
            .group_by(HireLedgerEntry.currency, HireLedgerEntry.kind)
        )
    ).all()
    billed: dict[str, int] = {}
    paid: dict[str, int] = {}
    for currency, kind, total in rows:
        target = paid if kind == LEDGER_PAID else billed
        target[currency] = target.get(currency, 0) + int(total)
    return [Balance(c, billed.get(c, 0), paid.get(c, 0)) for c in sorted(set(billed) | set(paid))]


async def ledger(session: AsyncSession, organization_id: uuid.UUID) -> list[HireLedgerEntry]:
    return list(
        (
            await session.scalars(
                select(HireLedgerEntry)
                .where(HireLedgerEntry.organization_id == organization_id)
                .order_by(HireLedgerEntry.created_at, HireLedgerEntry.id)
            )
        ).all()
    )


# --- reporting a hire -----------------------------------------------------------------


async def _next_invoice_number(session: AsyncSession, year: int) -> int:
    """The next number in ``year``. The upsert takes a row lock held until commit,
    so concurrent reports queue and a rolled-back report gives its number back."""
    stmt = (
        pg_insert(InvoiceSequence)
        .values(id=uuid7(), year=year, last_number=1)
        .on_conflict_do_update(
            index_elements=["year"],
            set_={"last_number": InvoiceSequence.last_number + 1, "updated_at": func.now()},
        )
        .returning(InvoiceSequence.last_number)
    )
    return int((await session.execute(stmt)).scalar_one())


async def _accepted_claim_exists(
    session: AsyncSession, organization_id: uuid.UUID, profile_id: uuid.UUID
) -> bool:
    found = await session.scalar(
        select(PriorContactClaim.id)
        .join(Introduction, Introduction.id == PriorContactClaim.introduction_id)
        .where(
            PriorContactClaim.organization_id == organization_id,
            PriorContactClaim.status == "accepted",
            Introduction.profile_id == profile_id,
        )
        .limit(1)
    )
    return found is not None


async def _latest_introduction(
    session: AsyncSession, organization_id: uuid.UUID, profile_id: uuid.UUID, on_or_before: date
) -> date | None:
    """The latest day this organization was introduced to the person (any role),
    on or before ``on_or_before``."""
    intros = (
        await session.scalars(
            select(Introduction)
            .join(Role, Role.id == Introduction.role_id)
            .where(
                Role.organization_id == organization_id,
                Introduction.profile_id == profile_id,
                Introduction.status == intros_service.ACCEPTED,
            )
        )
    ).all()
    days = [d for d in (introduced_on(i) for i in intros) if d <= on_or_before]
    return max(days) if days else None


@dataclass
class HireAssessment:
    """What reporting this hire would record, worked out before anything is saved
    (P3-S8: the fee is shown before the member confirms)."""

    intro: Any
    role: Any
    anchor: date | None
    currency: str
    fee: int
    status: str
    closed: str | None
    reported_on: date
    invoice_due_date: date | None
    refund_deadline: date | None
    reported_late: bool


async def assess_hire(
    session: AsyncSession,
    member: Membership,
    *,
    introduction_id: uuid.UUID,
    offer_signed_date: date,
    start_date: date,
    base_salary: int,
    currency: str,
) -> HireAssessment:
    """Check a hire report and work out its fee and dates. Writes nothing."""
    terms = t.get_terms()
    org_id = member.organization_id
    currency = currency.strip().upper()
    if not _CURRENCY.match(currency):
        raise BadRequestError("Currency is a three-letter code, e.g. USD.", code="bad_currency")
    if base_salary <= 0:
        raise BadRequestError("Base salary must be above zero.", code="bad_salary")
    reported_on = today()
    if offer_signed_date > reported_on:
        raise BadRequestError("The offer signed date is in the future.", code="bad_dates")
    if start_date < offer_signed_date:
        raise BadRequestError("The start date is before the offer was signed.", code="bad_dates")

    intro, role = await _org_intro(session, org_id, introduction_id)
    if intro.status != intros_service.ACCEPTED:
        raise ConflictError(
            "A hire can only be reported for an accepted introduction.",
            code="introduction_not_accepted",
        )
    if intro.profile_id is None:
        raise ConflictError("The person has deleted their account.", code="person_gone")
    if await session.scalar(select(Hire.id).where(Hire.introduction_id == intro.id)):
        raise ConflictError("A hire is already reported for this introduction.", code="hire_exists")

    anchor = await _latest_introduction(session, org_id, intro.profile_id, offer_signed_date)
    carries = anchor is not None and t.introduction_carries_fee(anchor, offer_signed_date, terms)
    waived = carries and await _accepted_claim_exists(session, org_id, intro.profile_id)
    fee = t.compute_fee(base_salary, terms.fee_rate) if carries and not waived else 0

    if not carries and anchor is None and offer_signed_date < introduced_on(intro):
        # P3-S8: say it plainly when the offer predates this introduction.
        status, closed = (
            VOID,
            (
                f"The offer was signed on {offer_signed_date}, before the introduction on "
                f"{introduced_on(intro)}, so this introduction does not carry a fee."
            ),
        )
    elif not carries:
        status, closed = (
            VOID,
            (
                "No introduction in the "
                f"{terms.introduction_validity_months} months before the offer was signed."
            ),
        )
    elif waived:
        status, closed = WAIVED, "Accepted prior-contact claim."
    else:
        status, closed = REPORTED, None

    fee_due = status == REPORTED
    return HireAssessment(
        intro=intro,
        role=role,
        anchor=anchor,
        currency=currency,
        fee=fee,
        status=status,
        closed=closed,
        reported_on=reported_on,
        invoice_due_date=t.invoice_due(offer_signed_date, terms) if fee_due else None,
        refund_deadline=t.refund_last_leaving_day(start_date, terms) if fee_due else None,
        reported_late=t.report_is_late(offer_signed_date, reported_on, terms),
    )


async def report_hire(
    session: AsyncSession,
    member: Membership,
    *,
    introduction_id: uuid.UUID,
    offer_signed_date: date,
    start_date: date,
    base_salary: int,
    currency: str,
    hired_role_title: str | None = None,
) -> Hire:
    """Record a hire against an accepted introduction and raise its fee.

    The fee is carried when the offer is signed within 12 months of the latest
    introduction of this person to this organization, for any role (the 12-month
    rule). Otherwise the hire is recorded ``void`` with a zero fee and no invoice.
    """
    terms = t.get_terms()
    org_id = member.organization_id
    a = await assess_hire(
        session,
        member,
        introduction_id=introduction_id,
        offer_signed_date=offer_signed_date,
        start_date=start_date,
        base_salary=base_salary,
        currency=currency,
    )
    intro, role, anchor, currency = a.intro, a.role, a.anchor, a.currency
    fee, status, closed, reported_on = a.fee, a.status, a.closed, a.reported_on
    hire = Hire(
        introduction_id=intro.id,
        organization_id=org_id,
        role_title=role.title,
        hired_role_title=hired_role_title,
        introduced_on=anchor if anchor is not None else introduced_on(intro),
        offer_signed_date=offer_signed_date,
        start_date=start_date,
        base_salary=base_salary,
        currency=currency,
        fee_amount=fee,
        invoice_due_date=t.invoice_due(offer_signed_date, terms) if fee else None,
        refund_deadline=t.refund_last_leaving_day(start_date, terms) if fee else None,
        status=status,
        closed_reason=closed,
        reported_on=reported_on,
        reported_late=t.report_is_late(offer_signed_date, reported_on, terms),
        reported_by=member.user_id,
    )
    session.add(hire)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "A hire is already reported for this introduction.", code="hire_exists"
        ) from exc

    if status == REPORTED:
        seq = await _next_invoice_number(session, reported_on.year)
        invoice = HireInvoice(
            hire_id=hire.id,
            organization_id=org_id,
            year=reported_on.year,
            seq=seq,
            number=f"{terms.invoice_prefix}-{reported_on.year}-{seq:04d}",
            issued_on=reported_on,
            due_on=t.invoice_due(offer_signed_date, terms),
            amount=fee,
            currency=currency,
        )
        session.add(invoice)
        hire.status = INVOICED
        await session.flush()
        await _ledger(session, hire, FEE_RAISED, fee, f"Invoice {invoice.number}")
    elif status == WAIVED:
        await _ledger(session, hire, LEDGER_WAIVED, 0, "Waived at report: prior contact")

    await audit(
        session,
        member.user_id,
        "hire.reported",
        "hires",
        hire.id,
        {
            "status": hire.status,
            "fee_amount": fee,
            "currency": currency,
            "reported_late": hire.reported_late,
            "introduced_on": hire.introduced_on,
        },
    )
    return hire


# --- admin: paid and void --------------------------------------------------------------


async def mark_paid(
    session: AsyncSession, actor_id: uuid.UUID, hire_id: uuid.UUID, paid_on: date | None = None
) -> Hire:
    hire = await get_hire(session, hire_id)
    if hire.status != INVOICED:
        raise ConflictError(
            f"A hire that is {hire.status} cannot be marked paid.", code="bad_state"
        )
    hire.status = PAID
    hire.paid_on = paid_on or today()
    await _ledger(session, hire, LEDGER_PAID, hire.fee_amount, f"Paid on {hire.paid_on}")
    await audit(session, actor_id, "hire.paid", "hires", hire.id, {"paid_on": hire.paid_on})
    return hire


async def void_hire(
    session: AsyncSession, actor_id: uuid.UUID, hire_id: uuid.UUID, reason: str
) -> Hire:
    """Void an unpaid hire (a mistaken report). A paid hire is refunded instead."""
    hire = await get_hire(session, hire_id)
    if hire.status not in (REPORTED, INVOICED):
        raise ConflictError(f"A hire that is {hire.status} cannot be voided.", code="bad_state")
    hire.status = VOID
    hire.closed_reason = reason
    if hire.fee_amount:
        await _ledger(session, hire, LEDGER_VOIDED, -hire.fee_amount, reason)
    await audit(session, actor_id, "hire.voided", "hires", hire.id, {"reason": reason})
    return hire


# --- refunds ---------------------------------------------------------------------------


def _require_owner(member: Membership) -> None:
    """B50: any approved member may report a hire; refunds and prior-contact claims,
    which change what the organization pays, are for owners only."""
    if member.role != OrgMemberRole.OWNER.value:
        raise ForbiddenError("Only an owner can do this.", code="owner_only")


async def request_refund(
    session: AsyncSession, member: Membership, hire_id: uuid.UUID, *, reason: str, left_on: date
) -> HireRefundRequest:
    """Record the company's report that the hire left. An eligible request waits
    for an admin (``pending``); an ineligible one is stored ``refused`` with why."""
    hire = await get_hire(session, hire_id, member.organization_id)
    _require_owner(member)  # B50: after the lookup, so another organization still gets 404
    if hire.status not in (INVOICED, PAID):
        raise ConflictError(f"A hire that is {hire.status} has no fee to refund.", code="bad_state")
    open_request = await session.scalar(
        select(HireRefundRequest.id).where(
            HireRefundRequest.hire_id == hire.id,
            HireRefundRequest.status.in_(("pending", "approved")),
        )
    )
    if open_request is not None:
        raise ConflictError("A refund request is already open for this hire.", code="refund_open")
    assert hire.start_date is not None
    reported_on = today()
    refusal = t.refund_refusal(
        start=hire.start_date,
        left_on=left_on,
        reason=reason,
        reported_on=reported_on,
        terms=t.get_terms(),
    )
    req = HireRefundRequest(
        hire_id=hire.id,
        reason=reason,
        left_on=left_on,
        reported_on=reported_on,
        status="refused" if refusal else "pending",
        refusal=refusal,
        filed_by=member.user_id,
    )
    session.add(req)
    await session.flush()
    await audit(
        session,
        member.user_id,
        "hire_refund.requested",
        "hire_refund_requests",
        req.id,
        {"hire_id": hire.id, "reason": reason, "left_on": left_on, "status": req.status},
    )
    return req


async def list_refund_requests(
    session: AsyncSession, status: str | None = "pending"
) -> list[HireRefundRequest]:
    stmt = select(HireRefundRequest).order_by(HireRefundRequest.created_at)
    if status:
        stmt = stmt.where(HireRefundRequest.status == status)
    return list((await session.scalars(stmt)).all())


async def decide_refund(
    session: AsyncSession,
    actor_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    approve: bool,
    reason: str | None = None,
) -> HireRefundRequest:
    req = await session.get(HireRefundRequest, request_id)
    if req is None:
        raise NotFoundError("No such refund request.")
    if req.status != "pending":
        raise ConflictError(f"This request is already {req.status}.", code="bad_state")
    hire = await get_hire(session, req.hire_id)
    req.decided_by, req.decided_at, req.decision_reason = actor_id, _now(), reason
    if approve:
        if hire.status not in (INVOICED, PAID):
            raise ConflictError(
                f"A hire that is {hire.status} cannot be refunded.", code="bad_state"
            )
        req.status = "approved"
        hire.status = REFUNDED
        hire.closed_reason = f"Refunded: {req.reason} on {req.left_on}"
        await _ledger(session, hire, LEDGER_REFUNDED, -hire.fee_amount, hire.closed_reason)
    else:
        req.status = "rejected"
    await audit(
        session,
        actor_id,
        f"hire_refund.{req.status}",
        "hire_refund_requests",
        req.id,
        {"hire_id": hire.id, "reason": reason},
    )
    return req


async def _company_recipients(
    session: AsyncSession, organization_id: uuid.UUID, filed_by: uuid.UUID | None
) -> list[uuid.UUID]:
    """Who hears about a decision: the member who filed it, and every owner."""
    from app.companies.models import OrgMember

    owners = await session.scalars(
        select(OrgMember.user_id).where(
            OrgMember.organization_id == organization_id, OrgMember.role == "owner"
        )
    )
    out = [filed_by] if filed_by else []
    out += [u for u in owners if u not in out]
    return out


async def _role_title(session: AsyncSession, introduction_id: uuid.UUID | None) -> str:
    if introduction_id is None:
        return "this role"
    title = await session.scalar(
        select(Role.title)
        .join(Introduction, Introduction.role_id == Role.id)
        .where(Introduction.id == introduction_id)
    )
    return title or "this role"


async def decision_emails(
    session: AsyncSession, decided: HireRefundRequest | PriorContactClaim
) -> list[EmailMessage]:
    """In-app notifications now (in the caller's transaction) and the emails to
    send after commit, for an admin's decision on a refund or a claim (L4)."""
    from app.companies.hires import emails
    from app.delivery import service as delivery

    if isinstance(decided, HireRefundRequest):
        hire = await get_hire(session, decided.hire_id)
        org_id, intro_id = hire.organization_id, hire.introduction_id
        approved = decided.status == "approved"
        kind = "hire_refund_decided"
    else:
        org_id, intro_id = decided.organization_id, decided.introduction_id
        approved = decided.status == "accepted"
        kind = "prior_contact_claim_decided"
    if org_id is None:
        return []
    title = await _role_title(session, intro_id)
    word = (
        ("approved" if approved else "not approved")
        if kind == "hire_refund_decided"
        else ("accepted" if approved else "not accepted")
    )
    what = "Refund" if kind == "hire_refund_decided" else "Prior-contact claim"
    payload = {"message": f"{what} {word}: {title}", "role_title": title, "approved": approved}
    out: list[EmailMessage] = []
    for user_id in await _company_recipients(session, org_id, decided.filed_by):
        await delivery.notify(session, user_id, kind, payload)
        to = await get_user_email(session, user_id)
        if not to:
            continue
        if isinstance(decided, HireRefundRequest):
            fee = f"{hire.currency} {hire.fee_amount:,}"
            out.append(
                emails.refund_decided(
                    to=to,
                    request_id=decided.id,
                    role_title=title,
                    fee=fee,
                    approved=approved,
                    reason=decided.decision_reason,
                )
            )
        else:
            out.append(
                emails.claim_decided(
                    to=to,
                    claim_id=decided.id,
                    role_title=title,
                    accepted=approved,
                    reason=decided.decision_reason,
                )
            )
    return out


# --- prior-contact claims ---------------------------------------------------------------


async def file_claim(
    session: AsyncSession,
    member: Membership,
    introduction_id: uuid.UUID,
    *,
    kind: str,
    contact_on: date,
    evidence_text: str | None = None,
    evidence_file: tuple[str, bytes, str | None] | None = None,  # (name, bytes, content type)
) -> PriorContactClaim:
    """The company says it was already in contact with the person before the
    introduction. Allowed within 10 business days of the introduction."""
    _require_owner(member)  # B50
    terms = t.get_terms()
    if kind not in CLAIM_KINDS:
        raise BadRequestError("Kind is 'applied' or 'role_discussed'.", code="bad_kind")
    if not (evidence_text and evidence_text.strip()) and evidence_file is None:
        raise BadRequestError("Give evidence: text or a file.", code="evidence_required")
    intro, _ = await _org_intro(session, member.organization_id, introduction_id)
    if intro.status != intros_service.ACCEPTED:
        raise ConflictError("The introduction has not happened.", code="introduction_not_accepted")
    day = introduced_on(intro)
    filed_on = today()
    deadline = t.claim_deadline(day, terms)
    if filed_on > deadline:
        raise ConflictError(
            f"Claims for this introduction closed on {deadline} "
            f"({terms.claim_window_business_days} business days after {day}).",
            code="claim_window_closed",
        )
    earliest = t.earliest_prior_contact(day, terms)
    if not earliest <= contact_on <= day:
        raise BadRequestError(
            f"The contact must be between {earliest} and {day}.", code="contact_out_of_window"
        )
    existing = await session.scalar(
        select(PriorContactClaim.id).where(
            PriorContactClaim.introduction_id == intro.id,
            PriorContactClaim.status.in_(("pending", "accepted")),
        )
    )
    if existing is not None:
        raise ConflictError("A claim is already open for this introduction.", code="claim_open")
    claim = PriorContactClaim(
        id=uuid7(),
        introduction_id=intro.id,
        organization_id=member.organization_id,
        kind=kind,
        contact_on=contact_on,
        evidence_text=evidence_text,
        status="pending",
        filed_by=member.user_id,
        filed_on=filed_on,
    )
    if evidence_file is not None:
        name, data, content_type = evidence_file
        if len(data) > MAX_EVIDENCE_BYTES:
            raise BadRequestError("The file is larger than 5 MB.", code="file_too_large")
        key = f"companies/{member.organization_id}/claims/{claim.id}"
        await get_file_store().put(key, data, content_type=content_type)
        claim.evidence_file_key, claim.evidence_file_name = key, name[:200]
    session.add(claim)
    await session.flush()
    await audit(
        session,
        member.user_id,
        "prior_contact_claim.filed",
        "prior_contact_claims",
        claim.id,
        {"introduction_id": intro.id, "kind": kind, "contact_on": contact_on},
    )
    return claim


async def get_claim(
    session: AsyncSession, claim_id: uuid.UUID, organization_id: uuid.UUID | None = None
) -> PriorContactClaim:
    claim = await session.get(PriorContactClaim, claim_id)
    if claim is None or (organization_id is not None and claim.organization_id != organization_id):
        raise NotFoundError("No such claim.")
    return claim


async def list_claims(
    session: AsyncSession, organization_id: uuid.UUID | None = None, status: str | None = None
) -> list[PriorContactClaim]:
    stmt = select(PriorContactClaim).order_by(PriorContactClaim.created_at)
    if organization_id is not None:
        stmt = stmt.where(PriorContactClaim.organization_id == organization_id)
    if status:
        stmt = stmt.where(PriorContactClaim.status == status)
    return list((await session.scalars(stmt)).all())


async def decide_claim(
    session: AsyncSession,
    actor_id: uuid.UUID,
    claim_id: uuid.UUID,
    *,
    accept: bool,
    reason: str | None = None,
) -> PriorContactClaim:
    """Accepting waives the fee of any hire of this person by this organization,
    now (a fee already raised is reversed) and later (reported with a zero fee)."""
    claim = await get_claim(session, claim_id)
    if claim.status != "pending":
        raise ConflictError(f"This claim is already {claim.status}.", code="bad_state")
    claim.status = "accepted" if accept else "rejected"
    claim.decided_by, claim.decided_at, claim.decision_reason = actor_id, _now(), reason
    waived: list[uuid.UUID] = []
    if accept:
        profile_id = await session.scalar(
            select(Introduction.profile_id).where(Introduction.id == claim.introduction_id)
        )
        hires = (
            await session.scalars(
                select(Hire)
                .join(Introduction, Introduction.id == Hire.introduction_id)
                .where(
                    Hire.organization_id == claim.organization_id,
                    Introduction.profile_id == profile_id,
                    Hire.status.in_((REPORTED, INVOICED, PAID)),
                )
            )
        ).all()
        for hire in hires:
            hire.status = WAIVED
            hire.closed_reason = "Accepted prior-contact claim."
            await _ledger(session, hire, LEDGER_WAIVED, -hire.fee_amount, "Prior contact accepted")
            waived.append(hire.id)
    await audit(
        session,
        actor_id,
        f"prior_contact_claim.{claim.status}",
        "prior_contact_claims",
        claim.id,
        {"reason": reason, "waived_hires": waived},
    )
    return claim


# --- export and delete (B37, B39) ------------------------------------------------------


async def _person_intro_ids(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    from app.people import service as people_service

    pids = await people_service.profile_ids_for_user(session, user_id)
    if not pids:
        return []
    return list(
        (
            await session.scalars(select(Introduction.id).where(Introduction.profile_id.in_(pids)))
        ).all()
    )


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Hires of the person, claims about them, and refund requests on their hires."""
    intro_ids = await _person_intro_ids(session, user_id)
    hire_ids = select(Hire.id).where(Hire.introduction_id.in_(intro_ids))
    return {
        "hires": await userdata.rows(
            session, select(Hire).where(Hire.introduction_id.in_(intro_ids))
        ),
        "prior_contact_claims": await userdata.rows(
            session,
            select(PriorContactClaim).where(PriorContactClaim.introduction_id.in_(intro_ids)),
            skip={"evidence_file_key"},
        ),
        "hire_refund_requests": await userdata.rows(
            session, select(HireRefundRequest).where(HireRefundRequest.hire_id.in_(hire_ids))
        ),
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """B39: the person's hires survive without a link to them (organization, role
    title, dates, base salary and fee stay). The hire keeps its introduction,
    which ``intros.delete_for_user`` then strips of the profile (P3-S3); claims
    about the person are deleted. Their
    id is removed from the rows they acted on as a company member.

    Must run before ``introductions`` are deleted."""
    out = userdata.Deletion()
    intro_ids = await _person_intro_ids(session, user_id)
    if intro_ids:
        claims = (
            await session.scalars(
                select(PriorContactClaim).where(PriorContactClaim.introduction_id.in_(intro_ids))
            )
        ).all()
        for claim in claims:
            if claim.evidence_file_key:
                out.files.append(claim.evidence_file_key)
            out.entity_ids.append(claim.id)
            await session.delete(claim)
        await session.flush()
        await session.execute(
            update(Hire)
            .where(Hire.introduction_id.in_(intro_ids))
            .values(notes=None, anonymised_at=_now())
        )
        # Only accepted introductions survive (P3-S3); unlink a hire from any other
        # (none should exist, as hires need an accepted introduction).
        gone = select(Introduction.id).where(
            Introduction.id.in_(intro_ids), Introduction.status != intros_service.ACCEPTED
        )
        await session.execute(
            update(Hire).where(Hire.introduction_id.in_(gone)).values(introduction_id=None)
        )
    await session.execute(update(Hire).where(Hire.reported_by == user_id).values(reported_by=None))
    for model in (HireRefundRequest, PriorContactClaim):
        await session.execute(update(model).where(model.filed_by == user_id).values(filed_by=None))
        await session.execute(
            update(model).where(model.decided_by == user_id).values(decided_by=None)
        )
    return out


async def organization_name(
    session: AsyncSession, organization_id: uuid.UUID
) -> tuple[str, str | None]:
    org = await session.get(Organization, organization_id)
    if org is None:
        raise NotFoundError("No such organization.")
    return org.name, org.domain
