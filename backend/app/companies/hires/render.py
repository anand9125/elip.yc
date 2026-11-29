# mypy: disable-error-code="no-untyped-call,attr-defined"
"""Render an invoice to a text-selectable PDF (reportlab, as in P2-S3)."""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

from app.core.config import get_settings


@dataclass(frozen=True)
class InvoiceDoc:
    number: str
    issued_on: date
    due_on: date
    organization: str
    domain: str | None
    candidate: str | None  # None once the person deleted their account
    role_title: str | None
    offer_signed_date: date
    start_date: date
    base_salary: int
    currency: str
    fee_rate: Decimal
    fee: int
    status: str
    invoice_due_days: int
    refund_window_months: int
    refund_report_days: int


def money(amount: int, currency: str) -> str:
    return f"{currency} {amount:,}"


def render_invoice(doc: InvoiceDoc) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    title = ParagraphStyle("t", parent=styles["Title"], fontSize=18, spaceAfter=4)
    body = ParagraphStyle("b", parent=styles["Normal"], fontSize=10, leading=14)
    small = ParagraphStyle("s", parent=styles["Normal"], fontSize=8.5, leading=11)

    def p(text: str, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(text), style)

    rate = f"{(doc.fee_rate * 100).normalize():f}%"
    lines = [
        p(f"Invoice {doc.number}", title),
        p(f"Issued: {doc.issued_on.isoformat()}"),
        p(f"Due: {doc.due_on.isoformat()}"),
        p(f"Status: {doc.status}"),
        Spacer(1, 4 * mm),
        p(f"From: {get_settings().public_name}"),
        p(f"Bill to: {doc.organization}" + (f" ({doc.domain})" if doc.domain else "")),
        Spacer(1, 4 * mm),
        p(f"Placement fee: {rate} of first-year base salary (base only)"),
        p(f"Hire: {doc.candidate or 'Candidate (account deleted)'}"),
        p(f"Role: {doc.role_title or 'Not given'}"),
        p(f"Offer signed: {doc.offer_signed_date.isoformat()}"),
        p(f"Start date: {doc.start_date.isoformat()}"),
        p(f"First-year base salary: {money(doc.base_salary, doc.currency)}"),
        p(f"Amount due: {money(doc.fee, doc.currency)}"),
        Spacer(1, 6 * mm),
        p(
            f"Terms: due {doc.invoice_due_days} days after the offer was signed. Full refund if the hire "
            "resigns or is let go for performance or conduct within "
            f"{doc.refund_window_months} months of the start date, reported within "
            f"{doc.refund_report_days} days of leaving. No tax is included.",
            small,
        ),
        p(
            "Payment: by bank transfer, outside this system. No payment processor is "
            "integrated; we mark the invoice paid once the transfer arrives.",
            small,
        ),
    ]
    out = io.BytesIO()
    SimpleDocTemplate(
        out,
        pagesize=A4,
        title=f"Invoice {doc.number}",
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    ).build(lines)
    return out.getvalue()
