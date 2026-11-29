"""P3-S5: hires, fees, invoices, refunds, prior-contact claims and the ledger."""

from __future__ import annotations

import asyncio
import io
import random
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pypdf import PdfReader
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import Membership
from app.companies.hires import service as svc
from app.companies.hires import terms as t
from app.companies.hires.models import HireInvoice, HireLedgerEntry, PriorContactClaim
from app.companies.models import Hire, Introduction, Organization, OrgMember, Role
from app.core.account import build_export, delete_account
from app.core.audit_models import AuditLog
from app.core.auth_models import User
from app.core.db import get_sessionmaker
from app.core.email import ConsoleEmailSender, get_email_sender
from app.core.errors import BadRequestError, ConflictError, NotFoundError
from app.people.models import Profile

ADMIN = {"X-Dev-User": "admin@elip.example.com", "X-Dev-Role": "admin"}
TERMS = t.get_terms()


class Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.day = date(2026, 11, 29)
        monkeypatch.setattr(svc, "today", lambda: self.day)

    def set(self, day: date) -> None:
        self.day = day


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


@dataclass
class Org:
    id: uuid.UUID
    member: Membership
    email: str
    roles: list[uuid.UUID]


async def make_org(db: AsyncSession, domain: str, roles: int = 2) -> Org:
    email = f"owner@{domain}"
    user = User(email=email, role="company_member")
    org = Organization(name=f"{domain.split('.')[0].title()} Inc", domain=domain, access="approved")
    db.add_all([user, org])
    await db.flush()
    db.add(OrgMember(organization_id=org.id, user_id=user.id, role="owner"))
    role_ids = []
    for i in range(roles):
        role = Role(organization_id=org.id, title=f"Engineer {i + 1}", raw_description="x")
        db.add(role)
        await db.flush()
        role_ids.append(role.id)
    await db.commit()
    return Org(org.id, Membership(org.id, user.id, "owner", "approved"), email, role_ids)


async def make_person(db: AsyncSession, name: str = "Asha Rao") -> tuple[uuid.UUID, uuid.UUID]:
    email = f"{uuid.uuid4().hex[:8]}@people.example.com"
    user = User(email=email, role="candidate")
    db.add(user)
    await db.flush()
    profile = Profile(user_id=user.id, full_name=name, contact_email=email, country="IN")
    db.add(profile)
    await db.commit()
    return user.id, profile.id


async def make_intro(
    db: AsyncSession,
    role_id: uuid.UUID,
    profile_id: uuid.UUID,
    on: date = date(2026, 10, 1),
    status: str = "accepted",
) -> uuid.UUID:
    intro = Introduction(
        role_id=role_id,
        profile_id=profile_id,
        status=status,
        decided_at=datetime(on.year, on.month, on.day, 12, tzinfo=UTC)
        if status == "accepted"
        else None,
    )
    db.add(intro)
    await db.commit()
    return intro.id


async def report(
    db: AsyncSession,
    org: Org,
    intro_id: uuid.UUID,
    *,
    offer: date = date(2026, 11, 20),
    start: date = date(2026, 12, 1),
    salary: int = 100_000,
    currency: str = "USD",
) -> Hire:
    hire = await svc.report_hire(
        db,
        org.member,
        introduction_id=intro_id,
        offer_signed_date=offer,
        start_date=start,
        base_salary=salary,
        currency=currency,
    )
    await db.commit()
    return hire


@pytest.fixture
async def acme(db: AsyncSession) -> Org:
    return await make_org(db, "acme.com")


# --- the fee ---------------------------------------------------------------------------


def test_fee_arithmetic_and_rounding() -> None:
    rate = Decimal("0.10")
    assert t.compute_fee(85_000, rate) == 8_500
    assert t.compute_fee(123_455, rate) == 12_346  # 12 345.5 rounds half up
    assert t.compute_fee(123_454, rate) == 12_345  # 12 345.4 rounds down
    assert t.compute_fee(123_445, rate) == 12_345  # 12 344.5 up (not banker's rounding)
    assert t.compute_fee(7_000_000, rate) == 700_000  # JPY: whole yen
    assert t.compute_fee(5, Decimal("0.125")) == 1  # 0.625
    assert t.compute_fee(4, Decimal("0.125")) == 1  # 0.5 up
    assert t.compute_fee(3, Decimal("0.125")) == 0  # 0.375
    # Exact decimals: no float drift on large salaries.
    assert t.compute_fee(999_999_999_995, rate) == 100_000_000_000
    with pytest.raises(ValueError):
        t.compute_fee(-1, rate)


def test_terms_are_named_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert TERMS.fee_rate == Decimal("0.10")
    assert (TERMS.invoice_due_days, TERMS.refund_window_months, TERMS.refund_report_days) == (
        14,
        3,
        14,
    )
    assert (TERMS.prior_contact_months, TERMS.claim_window_business_days) == (6, 10)
    assert (TERMS.introduction_validity_months, TERMS.hire_report_days) == (12, 30)
    monkeypatch.setenv("HIRES_FEE_RATE", "0.12")
    assert t.HireTerms().fee_rate == Decimal("0.12")


@pytest.mark.parametrize(
    ("salary", "currency", "fee"),
    [
        (85_000, "USD", 8_500),
        (64_995, "EUR", 6_500),
        (1_850_000, "INR", 185_000),
        (7_000_005, "JPY", 700_001),
    ],
)
async def test_fee_in_the_salary_currency_and_due_date(
    db: AsyncSession, acme: Org, clock: Clock, salary: int, currency: str, fee: int
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid)
    hire = await report(
        db, acme, intro, offer=date(2026, 11, 20), salary=salary, currency=currency.lower()
    )
    assert (hire.status, hire.fee_amount, hire.currency) == ("invoiced", fee, currency)
    assert hire.invoice_due_date == date(2026, 12, 4)  # offer + 14 days
    invoice = await svc.get_invoice(db, hire.id)
    assert invoice is not None and invoice.due_on == date(2026, 12, 4)
    assert (invoice.amount, invoice.currency, invoice.number) == (fee, currency, "INV-2026-0001")
    assert hire.refund_deadline == date(2027, 3, 1)  # start + 3 months
    assert not hire.reported_late


async def test_late_report_is_accepted_and_flagged(
    db: AsyncSession, acme: Org, clock: Clock
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 9, 1))
    clock.set(date(2026, 11, 29))
    on_time = await report(db, acme, intro, offer=date(2026, 10, 30), start=date(2026, 11, 2))
    assert not on_time.reported_late  # day 30
    _, pid2 = await make_person(db, "Kabir")
    intro2 = await make_intro(db, acme.roles[0], pid2, on=date(2026, 9, 1))
    late = await report(db, acme, intro2, offer=date(2026, 10, 29), start=date(2026, 11, 2))
    assert late.reported_late and late.status == "invoiced"  # day 31


async def test_bad_input_is_refused(db: AsyncSession, acme: Org, clock: Clock) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid)
    with pytest.raises(BadRequestError):
        await report(db, acme, intro, currency="US")
    with pytest.raises(BadRequestError):
        await report(db, acme, intro, offer=date(2026, 12, 1))  # future
    with pytest.raises(BadRequestError):
        await report(db, acme, intro, offer=date(2026, 11, 20), start=date(2026, 11, 1))


# --- one hire, accepted introductions only --------------------------------------------


async def test_one_hire_per_introduction(db: AsyncSession, acme: Org, clock: Clock) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid)
    await report(db, acme, intro)
    with pytest.raises(ConflictError) as err:
        await report(db, acme, intro)
    assert err.value.code == "hire_exists"


@pytest.mark.parametrize("status", ["requested", "declined", "expired"])
async def test_no_hire_without_an_accepted_introduction(
    db: AsyncSession, acme: Org, clock: Clock, status: str
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, status=status)
    with pytest.raises(ConflictError) as err:
        await report(db, acme, intro)
    assert err.value.code == "introduction_not_accepted"
    with pytest.raises(NotFoundError):
        await report(db, acme, uuid.uuid4())


# --- the 12-month rule -----------------------------------------------------------------


async def test_twelve_month_boundary(db: AsyncSession, acme: Org, clock: Clock) -> None:
    clock.set(date(2026, 12, 15))
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=date(2025, 11, 29))
    last_day = await report(db, acme, intro, offer=date(2026, 11, 29), start=date(2026, 12, 7))
    assert last_day.status == "invoiced" and last_day.fee_amount == 10_000

    _, pid2 = await make_person(db, "Lena")
    intro2 = await make_intro(db, acme.roles[0], pid2, on=date(2025, 11, 29))
    day_after = await report(db, acme, intro2, offer=date(2026, 11, 30), start=date(2026, 12, 7))
    assert day_after.status == "void" and day_after.fee_amount == 0
    assert await svc.get_invoice(db, day_after.id) is None
    assert "12 months" in (day_after.closed_reason or "")

    assert t.introduction_carries_fee(date(2024, 2, 29), date(2025, 2, 28), TERMS)  # clamp
    assert not t.introduction_carries_fee(date(2024, 2, 29), date(2025, 3, 1), TERMS)


async def test_fee_applies_whichever_role_they_were_hired_into(
    db: AsyncSession, acme: Org, clock: Clock
) -> None:
    """Hired against an old introduction for role 1, but introduced again for
    role 2 within 12 months: the fee is carried, anchored on the recent one."""
    clock.set(date(2026, 11, 29))
    _, pid = await make_person(db)
    old = await make_intro(db, acme.roles[0], pid, on=date(2024, 6, 1))
    await make_intro(db, acme.roles[1], pid, on=date(2026, 6, 1))
    hire = await report(db, acme, old, offer=date(2026, 11, 20))
    assert hire.status == "invoiced" and hire.introduced_on == date(2026, 6, 1)
    assert hire.role_title == "Engineer 1"


# --- invoice numbers --------------------------------------------------------------------


async def test_invoice_numbers_have_no_gaps_under_concurrent_hires(
    db: AsyncSession, acme: Org, clock: Clock
) -> None:
    intros = []
    for i in range(12):
        _, pid = await make_person(db, f"Person {i}")
        intros.append(await make_intro(db, acme.roles[i % 2], pid))
    # One introduction is not accepted: its report fails and must not burn a number.
    _, bad_pid = await make_person(db, "Declined")
    bad = await make_intro(db, acme.roles[0], bad_pid, status="declined")

    async def one(intro_id: uuid.UUID) -> str | None:
        async with get_sessionmaker()() as session:
            try:
                hire = await svc.report_hire(
                    session,
                    acme.member,
                    introduction_id=intro_id,
                    offer_signed_date=date(2026, 11, 20),
                    start_date=date(2026, 12, 1),
                    base_salary=90_000,
                    currency="USD",
                )
                await session.commit()
                return str(hire.id)
            except ConflictError:
                await session.rollback()
                return None

    results = await asyncio.gather(*(one(i) for i in [*intros[:6], bad, *intros[6:]]))
    assert sum(r is not None for r in results) == 12
    seqs = sorted((await db.scalars(select(HireInvoice.seq))).all())
    assert seqs == list(range(1, 13))
    numbers = set((await db.scalars(select(HireInvoice.number))).all())
    assert numbers == {f"INV-2026-{n:04d}" for n in range(1, 13)}
    # A new year starts at 1.
    clock.set(date(2027, 1, 4))
    _, pid = await make_person(db, "New year")
    hire = await report(
        db,
        acme,
        await make_intro(db, acme.roles[0], pid),
        offer=date(2027, 1, 4),
        start=date(2027, 2, 1),
    )
    inv = await svc.get_invoice(db, hire.id)
    assert inv is not None and inv.number == "INV-2027-0001"


# --- refunds ----------------------------------------------------------------------------


async def _hire_starting(db: AsyncSession, org: Org, start: date) -> Hire:
    _, pid = await make_person(db)
    intro = await make_intro(db, org.roles[0], pid, on=date(2025, 12, 1))
    return await report(db, org, intro, offer=date(2026, 1, 5), start=start)


async def _refund(db: AsyncSession, org: Org, hire: Hire, reason: str, left_on: date) -> Any:
    req = await svc.request_refund(db, org.member, hire.id, reason=reason, left_on=left_on)
    await db.commit()
    return req


async def test_refund_boundaries(db: AsyncSession, acme: Org, clock: Clock) -> None:
    # Start 31 January: three months later is clamped to 30 April.
    clock.set(date(2026, 1, 20))
    assert t.refund_last_leaving_day(date(2026, 1, 31), TERMS) == date(2026, 4, 30)

    last_day = await _hire_starting(db, acme, date(2026, 1, 31))
    first_out = await _hire_starting(db, acme, date(2026, 1, 31))
    late = await _hire_starting(db, acme, date(2026, 1, 31))
    wrong_reason = await _hire_starting(db, acme, date(2026, 1, 31))

    clock.set(date(2026, 5, 14))  # 14 days after 30 April
    ok = await _refund(db, acme, last_day, "resigned", date(2026, 4, 30))
    assert ok.status == "pending" and ok.refusal is None

    out = await _refund(db, acme, first_out, "performance", date(2026, 5, 1))
    assert out.status == "refused" and "refund window" in out.refusal

    clock.set(date(2026, 5, 15))  # 15 days after leaving
    too_late = await _refund(db, acme, late, "conduct", date(2026, 4, 30))
    assert too_late.status == "refused" and "more than 14 days" in too_late.refusal

    other = await _refund(db, acme, wrong_reason, "laid_off", date(2026, 3, 1))
    assert other.status == "refused" and "not covered" in other.refusal

    with pytest.raises(ConflictError):  # one open request per hire
        await _refund(db, acme, last_day, "resigned", date(2026, 4, 30))


async def test_admin_confirms_a_refund(db: AsyncSession, acme: Org, clock: Clock) -> None:
    clock.set(date(2026, 1, 20))
    hire = await _hire_starting(db, acme, date(2026, 2, 1))
    await svc.mark_paid(db, acme.member.user_id, hire.id)
    await db.commit()
    clock.set(date(2026, 3, 10))
    req = await _refund(db, acme, hire, "resigned", date(2026, 3, 1))
    await svc.decide_refund(db, acme.member.user_id, req.id, approve=True, reason="Confirmed")
    await db.commit()
    await db.refresh(hire)
    assert hire.status == "refunded"
    [bal] = await svc.balance(db, acme.id)
    assert (bal.billed, bal.paid, bal.outstanding) == (0, 10_000, -10_000)  # owed back
    with pytest.raises(ConflictError):
        await svc.decide_refund(db, acme.member.user_id, req.id, approve=True)


# --- prior contact ----------------------------------------------------------------------


async def _claim(
    db: AsyncSession, org: Org, intro: uuid.UUID, contact_on: date
) -> PriorContactClaim:
    claim = await svc.file_claim(
        db,
        org.member,
        intro,
        kind="applied",
        contact_on=contact_on,
        evidence_text="Applied via site",
    )
    await db.commit()
    return claim


async def test_claim_window_in_business_days(db: AsyncSession, acme: Org, clock: Clock) -> None:
    friday = date(2026, 11, 6)
    assert t.claim_deadline(friday, TERMS) == date(2026, 11, 20)  # weekends skipped
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=friday)
    _, pid2 = await make_person(db, "Kabir")
    intro2 = await make_intro(db, acme.roles[0], pid2, on=friday)

    clock.set(date(2026, 11, 20))
    assert (await _claim(db, acme, intro, date(2026, 6, 1))).status == "pending"
    clock.set(date(2026, 11, 23))
    with pytest.raises(ConflictError) as err:
        await _claim(db, acme, intro2, date(2026, 6, 1))
    assert err.value.code == "claim_window_closed"


async def test_claim_contact_must_be_in_the_six_months_before(
    db: AsyncSession, acme: Org, clock: Clock
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 11, 20))
    with pytest.raises(BadRequestError):
        await _claim(db, acme, intro, date(2026, 5, 19))
    with pytest.raises(BadRequestError):
        await svc.file_claim(db, acme.member, intro, kind="applied", contact_on=date(2026, 6, 1))
    assert (await _claim(db, acme, intro, date(2026, 5, 20))).status == "pending"


async def test_accepted_claim_waives_a_later_hire(
    db: AsyncSession, acme: Org, clock: Clock
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 11, 16))
    claim = await _claim(db, acme, intro, date(2026, 9, 1))
    await svc.decide_claim(db, acme.member.user_id, claim.id, accept=True)
    await db.commit()
    hire = await report(db, acme, intro, offer=date(2026, 11, 20))
    assert (hire.status, hire.fee_amount) == ("waived_prior_contact", 0)
    assert await svc.get_invoice(db, hire.id) is None
    assert await svc.balance(db, acme.id) == [svc.Balance("USD", 0, 0)]


async def test_rejected_claim_keeps_the_fee_and_late_acceptance_reverses_it(
    db: AsyncSession, acme: Org, clock: Clock
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 11, 16))
    claim = await _claim(db, acme, intro, date(2026, 9, 1))
    hire = await report(db, acme, intro, offer=date(2026, 11, 20))
    assert hire.status == "invoiced"
    await svc.decide_claim(db, acme.member.user_id, claim.id, accept=True)
    await db.commit()
    await db.refresh(hire)
    assert hire.status == "waived_prior_contact"
    assert (await svc.balance(db, acme.id))[0].billed == 0

    _, pid2 = await make_person(db, "Kabir")
    intro2 = await make_intro(db, acme.roles[0], pid2, on=date(2026, 11, 16))
    claim2 = await _claim(db, acme, intro2, date(2026, 9, 1))
    await svc.decide_claim(db, acme.member.user_id, claim2.id, accept=False, reason="No proof")
    await db.commit()
    assert (await report(db, acme, intro2)).status == "invoiced"


# --- the ledger -------------------------------------------------------------------------


async def test_ledger_rows_never_change(db: AsyncSession, acme: Org, clock: Clock) -> None:
    _, pid = await make_person(db)
    hire = await report(db, acme, await make_intro(db, acme.roles[0], pid))
    before = [(e.id, e.kind, e.amount, e.updated_at) for e in await svc.ledger(db, acme.id)]
    await svc.mark_paid(db, acme.member.user_id, hire.id)
    await db.commit()
    db.expire_all()
    after = [(e.id, e.kind, e.amount, e.updated_at) for e in await svc.ledger(db, acme.id)]
    assert after[: len(before)] == before and [k for _, k, _, _ in after] == ["fee_raised", "paid"]

    for sql in ("UPDATE hire_ledger SET amount = 0", "DELETE FROM hire_ledger"):
        with pytest.raises(DBAPIError, match="append-only"):
            await db.execute(text(sql))
        await db.rollback()
    assert len(await svc.ledger(db, acme.id)) == 2


async def test_ledger_balance_property(db: AsyncSession, clock: Clock) -> None:
    """For random sequences of events, the billed balance equals fees raised
    minus refunds, waivers and voids, per currency; outstanding = billed - paid."""
    rng = random.Random(20261129)
    for round_ in range(4):
        org = await make_org(db, f"prop{round_}.example.com", roles=1)
        expected: dict[str, dict[str, int]] = {}
        hires: list[Hire] = []
        for _ in range(14):
            currency = rng.choice(["USD", "EUR", "INR"])
            _, pid = await make_person(db)
            intro = await make_intro(db, org.roles[0], pid, on=date(2026, 11, 16))
            exp = expected.setdefault(currency, {"raised": 0, "minus": 0, "paid": 0})
            if rng.random() < 0.2:  # waived before the hire
                claim = await _claim(db, org, intro, date(2026, 10, 1))
                await svc.decide_claim(db, org.member.user_id, claim.id, accept=True)
                await db.commit()
            salary = rng.randrange(10_000, 5_000_000)
            hire = await report(db, org, intro, salary=salary, currency=currency)
            if hire.status == "invoiced":
                exp["raised"] += hire.fee_amount
                hires.append(hire)
        for hire in hires:
            exp = expected[hire.currency]
            action = rng.choice(["none", "pay", "void", "refund", "pay_refund", "waive"])
            if action in ("pay", "pay_refund"):
                await svc.mark_paid(db, org.member.user_id, hire.id)
                exp["paid"] += hire.fee_amount
            if action == "void":
                await svc.void_hire(db, org.member.user_id, hire.id, "mistake")
                exp["minus"] += hire.fee_amount
            if action in ("refund", "pay_refund"):
                clock.set(date(2026, 12, 10))
                req = await svc.request_refund(
                    db, org.member, hire.id, reason="resigned", left_on=date(2026, 12, 5)
                )
                await svc.decide_refund(db, org.member.user_id, req.id, approve=True)
                exp["minus"] += hire.fee_amount
                clock.set(date(2026, 11, 29))
            if action == "waive":
                intro_id = hire.introduction_id
                assert intro_id is not None
                claim = await _claim(db, org, intro_id, date(2026, 10, 1))
                await svc.decide_claim(db, org.member.user_id, claim.id, accept=True)
                exp["minus"] += hire.fee_amount
            await db.commit()
        got = {b.currency: b for b in await svc.balance(db, org.id)}
        assert set(got) == set(expected)
        for currency, exp in expected.items():
            b = got[currency]
            assert b.billed == exp["raised"] - exp["minus"]
            assert b.paid == exp["paid"] and b.outstanding == b.billed - b.paid


# --- deletion and export (B39) ------------------------------------------------------------


async def test_candidate_deletion_keeps_an_anonymised_hire(
    db: AsyncSession, acme: Org, clock: Clock, client: httpx.AsyncClient
) -> None:
    uid, pid = await make_person(db, "Asha Rao")
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 11, 16))
    await _claim(db, acme, intro, date(2026, 9, 1))
    hire = await report(db, acme, intro, salary=120_000)
    exported = await build_export(db, uid)
    assert exported["hires"][0]["id"] == str(hire.id)
    assert exported["prior_contact_claims"][0]["evidence_text"] == "Applied via site"

    pdf = (
        await client.get(
            f"/api/companies/hires/{hire.id}/invoice.pdf", headers={"X-Dev-User": acme.email}
        )
    ).content
    assert "Asha Rao" in _pdf_text(pdf)

    hire_id = hire.id
    assert await delete_account(db, uid)
    db.expire_all()
    kept = await db.get(Hire, hire_id)
    assert kept is not None and kept.anonymised_at is not None
    kept_intro = await db.get(Introduction, intro)
    assert kept_intro is not None and kept_intro.profile_id is None  # P3-S3 keeps it unlinked
    assert (kept.organization_id, kept.role_title, kept.base_salary, kept.fee_amount) == (
        acme.id,
        "Engineer 1",
        120_000,
        12_000,
    )
    assert kept.start_date == date(2026, 12, 1) and kept.offer_signed_date == date(2026, 11, 20)
    assert await db.scalar(select(PriorContactClaim.id)) is None
    pdf = (
        await client.get(
            f"/api/companies/hires/{hire_id}/invoice.pdf", headers={"X-Dev-User": acme.email}
        )
    ).content
    body = _pdf_text(pdf)
    assert "Asha Rao" not in body and "account deleted" in body and "12,000" in body
    assert len(await svc.ledger(db, acme.id)) == 1


# --- isolation, API and audit ---------------------------------------------------------------


def _pdf_text(data: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


async def test_cross_organization_isolation(
    db: AsyncSession, acme: Org, clock: Clock, client: httpx.AsyncClient
) -> None:
    other = await make_org(db, "globex.com")
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 11, 16))
    hire = await report(db, acme, intro)
    with pytest.raises(NotFoundError):
        await svc.get_hire(db, hire.id, other.id)
    with pytest.raises(NotFoundError):
        await report(db, other, intro)
    with pytest.raises(NotFoundError):
        await svc.request_refund(
            db, other.member, hire.id, reason="resigned", left_on=date(2026, 12, 2)
        )
    with pytest.raises(NotFoundError):
        await svc.file_claim(
            db, other.member, intro, kind="applied", contact_on=date(2026, 9, 1), evidence_text="x"
        )

    g = {"X-Dev-User": other.email}
    for path in (f"/api/companies/hires/{hire.id}", f"/api/companies/hires/{hire.id}/invoice.pdf"):
        assert (await client.get(path, headers=g)).status_code == 404
    r = await client.post(
        f"/api/companies/hires/{hire.id}/refunds",
        json={"reason": "resigned", "left_on": "2026-12-02"},
        headers=g,
    )
    assert r.status_code == 404
    assert (await client.get("/api/companies/hires", headers=g)).json() == []
    assert (await client.get("/api/companies/hires/account", headers=g)).json()["balances"] == []
    assert (await client.get("/api/admin/hires", headers=g)).status_code == 403


async def test_api_end_to_end_and_audit(
    db: AsyncSession, acme: Org, clock: Clock, client: httpx.AsyncClient
) -> None:
    h = {"X-Dev-User": acme.email}
    _, pid = await make_person(db, "Lena Vogel")
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 11, 16))
    r = await client.post(
        "/api/companies/hires/claims",
        data={"introduction_id": str(intro), "kind": "role_discussed", "contact_on": "2026-08-01"},
        files={"evidence_file": ("thread.txt", b"We spoke in August", "text/plain")},
        headers=h,
    )
    assert r.status_code == 201, r.text
    claim_id = r.json()["id"]
    assert r.json()["evidence_file_name"] == "thread.txt"
    # L4: admins download the evidence; the company side has no such route.
    got = await client.get(f"/api/admin/hires/claims/{claim_id}/evidence", headers=ADMIN)
    assert got.status_code == 200 and got.content == b"We spoke in August"
    assert 'attachment; filename="thread.txt"' in got.headers["content-disposition"]
    assert (
        await client.get(f"/api/admin/hires/claims/{claim_id}/evidence", headers=h)
    ).status_code == 403
    outbox = get_email_sender()
    assert isinstance(outbox, ConsoleEmailSender)
    outbox.sent.clear()
    r = await client.post(
        f"/api/admin/hires/claims/{claim_id}/decide",
        json={"approve": False, "reason": "The thread is after the introduction."},
        headers=ADMIN,
    )
    assert r.json()["status"] == "rejected"
    # L4: the company hears about the decision, in the shared layout.
    [mail] = [m for m in outbox.sent if m.to == acme.email]
    assert mail.subject.startswith("Prior-contact claim not accepted")
    assert mail.html and "The thread is after the introduction." in mail.text
    assert "/company/hires" in mail.text

    r = await client.post(
        "/api/companies/hires",
        json={
            "introduction_id": str(intro),
            "offer_signed_date": "2026-11-20",
            "start_date": "2026-12-01",
            "base_salary": 95_000,
            "currency": "EUR",
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    hire = r.json()
    assert hire["status"] == "invoiced" and hire["fee_amount"] == 9_500
    assert hire["invoice"]["number"] == "INV-2026-0001"
    assert (await client.get(f"/api/companies/hires/{hire['id']}", headers=h)).json()["id"] == hire[
        "id"
    ]

    pdf = await client.get(f"/api/companies/hires/{hire['id']}/invoice.pdf", headers=h)
    assert pdf.headers["content-type"] == "application/pdf"
    body = _pdf_text(pdf.content)
    assert "INV-2026-0001" in body and "EUR 9,500" in body and "2026-12-04" in body
    assert "Lena Vogel" in body and "No payment processor" in body

    r = await client.post(
        f"/api/admin/hires/{hire['id']}/paid", json={"paid_on": "2026-11-28"}, headers=ADMIN
    )
    assert r.json()["status"] == "paid"
    assert (
        await client.post(
            f"/api/admin/hires/{hire['id']}/void", json={"reason": "x"}, headers=ADMIN
        )
    ).status_code == 409
    clock.set(date(2026, 12, 20))
    r = await client.post(
        f"/api/companies/hires/{hire['id']}/refunds",
        json={"reason": "conduct", "left_on": "2026-12-15"},
        headers=h,
    )
    assert r.json()["status"] == "pending"
    pending = (await client.get("/api/admin/hires/refunds", headers=ADMIN)).json()
    assert [p["id"] for p in pending] == [r.json()["id"]]
    r = await client.post(
        f"/api/admin/hires/refunds/{r.json()['id']}/decide", json={"approve": True}, headers=ADMIN
    )
    assert r.json()["status"] == "approved"
    assert any(m.to == acme.email and m.subject.startswith("Refund approved") for m in outbox.sent)
    account = (await client.get("/api/companies/hires/account", headers=h)).json()
    assert account["balances"] == [
        {"currency": "EUR", "billed": 0, "paid": 9_500, "outstanding": -9_500}
    ]
    assert [e["kind"] for e in account["ledger"]] == ["fee_raised", "paid", "refunded"]
    assert (await client.get("/api/admin/hires", headers=ADMIN)).json()[0]["status"] == "refunded"

    actions = set((await db.scalars(select(AuditLog.action))).all())
    assert {
        "prior_contact_claim.filed",
        "prior_contact_claim.rejected",
        "hire.reported",
        "hire.paid",
        "hire_refund.requested",
        "hire_refund.approved",
    } <= actions
    assert (
        await db.scalar(select(HireLedgerEntry.id).where(HireLedgerEntry.kind == "voided")) is None
    )


async def test_write_sample_invoice_text(
    db: AsyncSession,
    acme: Org,
    clock: Clock,
    client: httpx.AsyncClient,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Renders one invoice; its text is copied into the P3-S5 report."""
    _, pid = await make_person(db, "Asha Rao")
    hire = await report(
        db, acme, await make_intro(db, acme.roles[0], pid), salary=1_850_000, currency="INR"
    )
    pdf = await client.get(
        f"/api/companies/hires/{hire.id}/invoice.pdf", headers={"X-Dev-User": acme.email}
    )
    out = tmp_path_factory.getbasetemp() / "sample_invoice.txt"
    out.write_text(_pdf_text(pdf.content))
    assert "INR 185,000" in out.read_text()


# --- P3-S8: the fee shown before confirming, and the terms -------------------------------


async def test_preview_matches_the_hire_it_would_record(
    db: AsyncSession, client: httpx.AsyncClient, acme: Org, clock: Clock
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid)
    body = {
        "introduction_id": str(intro),
        "offer_signed_date": "2026-11-20",
        "start_date": "2026-12-01",
        "base_salary": 1_850_005,
        "currency": "inr",
    }
    got = await client.post(
        "/api/companies/hires/preview", json=body, headers={"X-Dev-User": acme.email}
    )
    assert got.status_code == 200, got.text
    p = got.json()
    assert p["fee_amount"] == 185_001  # 185,000.5 rounds half up
    assert p["currency"] == "INR" and p["status"] == "invoiced"
    assert p["invoice_due_date"] == "2026-12-04" and p["refund_deadline"] == "2027-03-01"
    # Nothing was saved.
    assert (
        await client.get("/api/companies/hires", headers={"X-Dev-User": acme.email})
    ).json() == []
    made = await client.post("/api/companies/hires", json=body, headers={"X-Dev-User": acme.email})
    assert made.status_code == 201, made.text
    h = made.json()
    assert (h["fee_amount"], h["invoice_due_date"], h["refund_deadline"]) == (
        p["fee_amount"],
        p["invoice_due_date"],
        p["refund_deadline"],
    )
    terms = await client.get("/api/companies/hires/terms", headers={"X-Dev-User": acme.email})
    assert terms.json()["fee_rate"] == 0.1 and terms.json()["invoice_due_days"] == 14
    assert terms.json()["refundable_reasons"] == ["conduct", "performance", "resigned"]


async def test_preview_says_when_the_offer_is_before_the_introduction(
    db: AsyncSession, client: httpx.AsyncClient, acme: Org, clock: Clock
) -> None:
    _, pid = await make_person(db)
    intro = await make_intro(db, acme.roles[0], pid, on=date(2026, 11, 20))
    got = await client.post(
        "/api/companies/hires/preview",
        json={
            "introduction_id": str(intro),
            "offer_signed_date": "2026-11-10",
            "start_date": "2026-11-15",
            "base_salary": 100_000,
            "currency": "USD",
        },
        headers={"X-Dev-User": acme.email},
    )
    assert got.status_code == 200, got.text
    p = got.json()
    assert p["status"] == "void" and p["fee_amount"] == 0
    assert p["closed_reason"] == (
        "The offer was signed on 2026-11-10, before the introduction on 2026-11-20, "
        "so this introduction does not carry a fee."
    )
