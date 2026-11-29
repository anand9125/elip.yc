"""HTTP routes for hires: company side under ``/api/companies/hires``, admin side
under ``/api/admin/hires``."""

from __future__ import annotations

import mimetypes
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.access import CurrentMember
from app.companies.hires import render
from app.companies.hires import service as svc
from app.companies.hires import terms as t
from app.companies.hires.models import HireInvoice, HireRefundRequest, PriorContactClaim
from app.companies.intros.service import send_all
from app.companies.models import Hire
from app.contracts.enums import UserRole
from app.core.auth import CurrentUser, require_role
from app.core.db import get_session
from app.core.errors import NotFoundError
from app.core.files import get_file_store

router = APIRouter(prefix="/hires", tags=["hires"])
admin_router = APIRouter(prefix="/admin/hires", tags=["hires", "admin"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
Admin = Annotated[CurrentUser, Depends(require_role(UserRole.ADMIN))]


# --- schemas ------------------------------------------------------------------------


class HireIn(BaseModel):
    introduction_id: uuid.UUID
    offer_signed_date: date
    start_date: date
    base_salary: int = Field(gt=0, description="First-year base salary, whole currency units")
    currency: str = Field(min_length=3, max_length=3)
    hired_role_title: str | None = Field(default=None, max_length=300)


class InvoiceOut(BaseModel):
    number: str
    issued_on: date
    due_on: date
    amount: int
    currency: str


class HireOut(BaseModel):
    id: uuid.UUID
    introduction_id: uuid.UUID | None
    organization_id: uuid.UUID | None
    role_title: str | None
    hired_role_title: str | None
    introduced_on: date | None
    offer_signed_date: date | None
    start_date: date | None
    base_salary: int
    currency: str
    fee_amount: int
    invoice_due_date: date | None
    refund_deadline: date | None
    status: str
    closed_reason: str | None
    reported_on: date | None
    reported_late: bool
    paid_on: date | None
    anonymised: bool
    invoice: InvoiceOut | None
    created_at: datetime


class RefundIn(BaseModel):
    reason: Literal["resigned", "performance", "conduct", "laid_off", "mutual", "other"]
    left_on: date


class RefundOut(BaseModel):
    id: uuid.UUID
    hire_id: uuid.UUID
    reason: str
    left_on: date
    reported_on: date
    status: str
    refusal: str | None
    decision_reason: str | None


class ClaimOut(BaseModel):
    id: uuid.UUID
    introduction_id: uuid.UUID
    organization_id: uuid.UUID
    kind: str
    contact_on: date
    evidence_text: str | None
    evidence_file_name: str | None
    status: str
    filed_on: date
    decision_reason: str | None


class BalanceOut(BaseModel):
    currency: str
    billed: int
    paid: int
    outstanding: int


class LedgerOut(BaseModel):
    id: uuid.UUID
    hire_id: uuid.UUID
    kind: str
    amount: int
    currency: str
    occurred_on: date
    note: str | None


class AccountOut(BaseModel):
    balances: list[BalanceOut]
    ledger: list[LedgerOut]


class PaidIn(BaseModel):
    paid_on: date | None = None


class DecideIn(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=2000)


class VoidIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


async def _out(session: AsyncSession, hire: Hire) -> HireOut:
    inv: HireInvoice | None = await svc.get_invoice(session, hire.id)
    return HireOut(
        **{
            k: getattr(hire, k) for k in HireOut.model_fields if hasattr(hire, k) and k != "invoice"
        },
        anonymised=hire.anonymised_at is not None,
        invoice=InvoiceOut.model_validate(inv, from_attributes=True) if inv else None,
    )


def _refund(r: HireRefundRequest) -> RefundOut:
    return RefundOut.model_validate(r, from_attributes=True)


def _claim(c: PriorContactClaim) -> ClaimOut:
    return ClaimOut.model_validate(c, from_attributes=True)


# --- company side -----------------------------------------------------------------------


class TermsOut(BaseModel):
    """The published fee terms (``HireTerms``), so the screens say them plainly."""

    fee_rate: float
    invoice_due_days: int
    refund_window_months: int
    refund_report_days: int
    refundable_reasons: list[str]
    prior_contact_months: int
    claim_window_business_days: int
    introduction_validity_months: int
    hire_report_days: int


class PreviewIn(BaseModel):
    introduction_id: uuid.UUID
    offer_signed_date: date
    start_date: date
    base_salary: int = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)


class PreviewOut(BaseModel):
    """What reporting this hire would record. Nothing is saved."""

    fee_amount: int
    currency: str
    base_salary: int
    fee_rate: float
    status: Literal["invoiced", "waived_prior_contact", "void"]
    closed_reason: str | None
    introduced_on: date | None
    invoice_due_date: date | None
    refund_deadline: date | None
    reported_late: bool


@router.get("/terms", response_model=TermsOut)
async def terms(member: CurrentMember) -> TermsOut:
    """The fee terms every hire is worked out by (P3-S8)."""
    tm = t.get_terms()
    return TermsOut(
        fee_rate=float(tm.fee_rate),
        invoice_due_days=tm.invoice_due_days,
        refund_window_months=tm.refund_window_months,
        refund_report_days=tm.refund_report_days,
        refundable_reasons=sorted(t.REFUNDABLE_REASONS),
        prior_contact_months=tm.prior_contact_months,
        claim_window_business_days=tm.claim_window_business_days,
        introduction_validity_months=tm.introduction_validity_months,
        hire_report_days=tm.hire_report_days,
    )


@router.post("/preview", response_model=PreviewOut)
async def preview(body: PreviewIn, member: CurrentMember, session: Session) -> PreviewOut:
    """The fee, due date and refund window this hire would get, before it is reported."""
    a = await svc.assess_hire(session, member, **body.model_dump())
    await session.rollback()
    return PreviewOut(
        fee_amount=a.fee,
        currency=a.currency,
        base_salary=body.base_salary,
        fee_rate=float(t.get_terms().fee_rate),
        status="invoiced" if a.status == svc.REPORTED else a.status,
        closed_reason=a.closed,
        introduced_on=a.anchor,
        invoice_due_date=a.invoice_due_date,
        refund_deadline=a.refund_deadline,
        reported_late=a.reported_late,
    )


@router.post("", response_model=HireOut, status_code=status.HTTP_201_CREATED)
async def report(body: HireIn, member: CurrentMember, session: Session) -> HireOut:
    """Report a hire against an accepted introduction. The invoice is raised at once."""
    hire = await svc.report_hire(session, member, **body.model_dump())
    out = await _out(session, hire)
    await session.commit()
    return out


@router.get("", response_model=list[HireOut])
async def list_hires(member: CurrentMember, session: Session) -> list[HireOut]:
    return [await _out(session, h) for h in await svc.list_hires(session, member.organization_id)]


@router.get("/account", response_model=AccountOut)
async def account(member: CurrentMember, session: Session) -> AccountOut:
    """The organization's ledger and its balance per currency."""
    return AccountOut(
        balances=[
            BalanceOut(currency=b.currency, billed=b.billed, paid=b.paid, outstanding=b.outstanding)
            for b in await svc.balance(session, member.organization_id)
        ],
        ledger=[
            LedgerOut.model_validate(e, from_attributes=True)
            for e in await svc.ledger(session, member.organization_id)
        ],
    )


@router.get("/claims", response_model=list[ClaimOut])
async def list_claims(member: CurrentMember, session: Session) -> list[ClaimOut]:
    return [_claim(c) for c in await svc.list_claims(session, member.organization_id)]


@router.post("/claims", response_model=ClaimOut, status_code=status.HTTP_201_CREATED)
async def file_claim(
    member: CurrentMember,
    session: Session,
    introduction_id: Annotated[uuid.UUID, Form()],
    kind: Annotated[Literal["applied", "role_discussed"], Form()],
    contact_on: Annotated[date, Form()],
    evidence_text: Annotated[str | None, Form(max_length=10000)] = None,
    evidence_file: Annotated[UploadFile | None, File()] = None,
) -> ClaimOut:
    """Claim prior contact (multipart form: evidence text, a file, or both)."""
    upload = None
    if evidence_file is not None:
        upload = (
            evidence_file.filename or "evidence",
            await evidence_file.read(),
            evidence_file.content_type,
        )
    claim = await svc.file_claim(
        session,
        member,
        introduction_id,
        kind=kind,
        contact_on=contact_on,
        evidence_text=evidence_text,
        evidence_file=upload,
    )
    await session.commit()
    return _claim(claim)


@router.get("/{hire_id}", response_model=HireOut)
async def read(hire_id: uuid.UUID, member: CurrentMember, session: Session) -> HireOut:
    return await _out(session, await svc.get_hire(session, hire_id, member.organization_id))


async def invoice_pdf_bytes(session: AsyncSession, hire: Hire) -> tuple[str, bytes]:
    inv = await svc.get_invoice(session, hire.id)
    if inv is None or hire.offer_signed_date is None or hire.start_date is None:
        raise NotFoundError("This hire has no invoice.")
    terms = t.get_terms()
    name, domain = await svc.organization_name(session, inv.organization_id)
    doc = render.InvoiceDoc(
        number=inv.number,
        issued_on=inv.issued_on,
        due_on=inv.due_on,
        organization=name,
        domain=domain,
        candidate=await svc.candidate_name(session, hire),
        role_title=hire.hired_role_title or hire.role_title,
        offer_signed_date=hire.offer_signed_date,
        start_date=hire.start_date,
        base_salary=hire.base_salary,
        currency=inv.currency,
        fee_rate=terms.fee_rate,
        fee=inv.amount,
        status=hire.status,
        invoice_due_days=terms.invoice_due_days,
        refund_window_months=terms.refund_window_months,
        refund_report_days=terms.refund_report_days,
    )
    return inv.number, render.render_invoice(doc)


@router.get("/{hire_id}/invoice.pdf")
async def invoice_pdf(hire_id: uuid.UUID, member: CurrentMember, session: Session) -> Response:
    hire = await svc.get_hire(session, hire_id, member.organization_id)
    number, pdf = await invoice_pdf_bytes(session, hire)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{number}.pdf"'},
    )


@router.get("/{hire_id}/refunds", response_model=list[RefundOut])
async def list_refunds(
    hire_id: uuid.UUID, member: CurrentMember, session: Session
) -> list[RefundOut]:
    hire = await svc.get_hire(session, hire_id, member.organization_id)
    return [
        _refund(r) for r in await svc.list_refund_requests(session, None) if r.hire_id == hire.id
    ]


@router.post("/{hire_id}/refunds", response_model=RefundOut, status_code=status.HTTP_201_CREATED)
async def request_refund(
    hire_id: uuid.UUID, body: RefundIn, member: CurrentMember, session: Session
) -> RefundOut:
    """Report that the hire left. ``status`` is ``pending`` (eligible, an admin
    confirms) or ``refused`` with ``refusal`` saying why."""
    req = await svc.request_refund(
        session, member, hire_id, reason=body.reason, left_on=body.left_on
    )
    await session.commit()
    return _refund(req)


# --- admin side --------------------------------------------------------------------------


@admin_router.get("", response_model=list[HireOut])
async def admin_list(admin: Admin, session: Session, status: str | None = None) -> list[HireOut]:
    return [await _out(session, h) for h in await svc.list_hires(session, None, status)]


@admin_router.get("/refunds", response_model=list[RefundOut])
async def admin_refunds(
    admin: Admin, session: Session, status: str | None = "pending"
) -> list[RefundOut]:
    return [_refund(r) for r in await svc.list_refund_requests(session, status)]


@admin_router.get("/claims", response_model=list[ClaimOut])
async def admin_claims(
    admin: Admin, session: Session, status: str | None = "pending"
) -> list[ClaimOut]:
    return [_claim(c) for c in await svc.list_claims(session, None, status)]


@admin_router.post("/{hire_id}/paid", response_model=HireOut)
async def mark_paid(hire_id: uuid.UUID, body: PaidIn, admin: Admin, session: Session) -> HireOut:
    """Record a payment received outside the system (no payment processor)."""
    hire = await svc.mark_paid(session, admin.id, hire_id, body.paid_on)
    out = await _out(session, hire)
    await session.commit()
    return out


@admin_router.post("/{hire_id}/void", response_model=HireOut)
async def void(hire_id: uuid.UUID, body: VoidIn, admin: Admin, session: Session) -> HireOut:
    hire = await svc.void_hire(session, admin.id, hire_id, body.reason)
    out = await _out(session, hire)
    await session.commit()
    return out


@admin_router.post("/refunds/{request_id}/decide", response_model=RefundOut)
async def decide_refund(
    request_id: uuid.UUID, body: DecideIn, admin: Admin, session: Session
) -> RefundOut:
    req = await svc.decide_refund(
        session, admin.id, request_id, approve=body.approve, reason=body.reason
    )
    messages = await svc.decision_emails(session, req)
    await session.commit()
    await send_all(messages)
    return _refund(req)


@admin_router.get("/claims/{claim_id}/evidence")
async def claim_evidence(claim_id: uuid.UUID, admin: Admin, session: Session) -> Response:
    """The file a company attached to a prior-contact claim (admins only, L4)."""
    claim = await svc.get_claim(session, claim_id)
    if not claim.evidence_file_key:
        raise NotFoundError("This claim has no file.")
    data = await get_file_store().get(claim.evidence_file_key)
    raw = claim.evidence_file_name or "evidence"
    name = (
        "".join(c for c in raw if c.isascii() and c.isprintable() and c not in '"\\;') or "evidence"
    )
    media = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return Response(
        data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@admin_router.post("/claims/{claim_id}/decide", response_model=ClaimOut)
async def decide_claim(
    claim_id: uuid.UUID, body: DecideIn, admin: Admin, session: Session
) -> ClaimOut:
    claim = await svc.decide_claim(
        session, admin.id, claim_id, accept=body.approve, reason=body.reason
    )
    messages = await svc.decision_emails(session, claim)
    await session.commit()
    await send_all(messages)
    return _claim(claim)
