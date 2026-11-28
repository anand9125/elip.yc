"""Invoices, the invoice counter, the money ledger, refund requests and
prior-contact claims. ``hires`` itself lives in ``app.companies.models``.

Person links are plain ids (``reported_by``, ``filed_by``, ``decided_by``),
not foreign keys. The ledger holds no person id at all (the actor is in
``audit_log``), so it never needs changing: these rows are the organization's books.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class HireInvoice(Base):
    """One per fee-carrying hire. ``number`` is ``<prefix>-<year>-<seq:04d>``."""

    __tablename__ = "hire_invoices"
    __table_args__ = (
        Index("uq_hire_invoices_hire_id", "hire_id", unique=True),
        Index("uq_hire_invoices_year_seq", "year", "seq", unique=True),
        Index("ix_hire_invoices_organization_id", "organization_id"),
    )

    hire_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("hires.id", ondelete="RESTRICT"), nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    issued_on: Mapped[date] = mapped_column(Date, nullable=False)
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)


class InvoiceSequence(Base):
    """The last invoice number used in a year. Incremented under a row lock in the
    same transaction as the invoice, so numbers have no gaps."""

    __tablename__ = "invoice_sequences"
    __table_args__ = (Index("uq_invoice_sequences_year", "year", unique=True),)

    year: Mapped[int] = mapped_column(Integer, nullable=False)
    last_number: Mapped[int] = mapped_column(Integer, nullable=False)


class HireLedgerEntry(Base):
    """Append-only. A database trigger refuses UPDATE and DELETE.

    ``amount`` is signed: what the entry does to the organization's billed balance
    in ``currency`` (fee_raised +, refunded/waived/voided -). ``paid`` entries carry
    the amount paid and do not change the billed balance.
    """

    __tablename__ = "hire_ledger"
    __table_args__ = (
        Index("ix_hire_ledger_organization_id_created_at", "organization_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False
    )
    hire_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("hires.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)


# The guard is created by migration p3s5_hires (the test database is migrated too).
LEDGER_GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION hire_ledger_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'hire_ledger is append-only (% refused)', TG_OP;
END;
$$ LANGUAGE plpgsql
"""
LEDGER_GUARD_TRIGGER = """
CREATE TRIGGER hire_ledger_append_only BEFORE UPDATE OR DELETE ON hire_ledger
FOR EACH ROW EXECUTE FUNCTION hire_ledger_append_only()
"""


class HireRefundRequest(Base):
    """status: ``pending`` (eligible, waiting for an admin), ``refused`` (not
    eligible, with the reason), ``approved`` or ``rejected`` (admin)."""

    __tablename__ = "hire_refund_requests"
    __table_args__ = (Index("ix_hire_refund_requests_hire_id", "hire_id"),)

    hire_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("hires.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    left_on: Mapped[date] = mapped_column(Date, nullable=False)
    reported_on: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    refusal: Mapped[str | None] = mapped_column(Text)
    filed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)


class PriorContactClaim(Base):
    """A company's claim it was already in contact with the person. It is about
    the person, so account deletion removes it (the hire keeps its status)."""

    __tablename__ = "prior_contact_claims"
    __table_args__ = (
        Index("ix_prior_contact_claims_introduction_id", "introduction_id"),
        Index("ix_prior_contact_claims_organization_id", "organization_id"),
    )

    introduction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("introductions.id", ondelete="CASCADE"), nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # applied | role_discussed
    contact_on: Mapped[date] = mapped_column(Date, nullable=False)
    evidence_text: Mapped[str | None] = mapped_column(Text)
    evidence_file_key: Mapped[str | None] = mapped_column(Text)
    evidence_file_name: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    filed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    filed_on: Mapped[date] = mapped_column(Date, nullable=False)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[str | None] = mapped_column(Text)
