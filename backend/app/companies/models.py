"""Company-side tables: organizations, roles, shortlists, introductions, hires."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import (
    HireStatus,
    IntroductionStatus,
    OrganizationAccess,
    OrgMemberRole,
    RoleStatus,
)
from app.core.db import Base, enum_check


class Organization(Base):
    __tablename__ = "organizations"
    __table_args__ = (
        enum_check("access", OrganizationAccess),
        Index("uq_organizations_domain", "domain", unique=True),
    )

    name: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255))  # lower case; employer blocks match it
    access: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=OrganizationAccess.PENDING.value,
        server_default="pending",
    )
    # The `companies` row its hosted jobs are posted under.
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="SET NULL")
    )
    # P3-S1: profile, the admin decision, and closing.
    description: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)  # the access request's note
    allow_any_email_domain: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrgMember(Base):
    __tablename__ = "org_members"
    __table_args__ = (
        enum_check("role", OrgMemberRole),
        Index("uq_org_members_organization_id_user_id", "organization_id", "user_id", unique=True),
        Index("ix_org_members_user_id", "user_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(
        String(32), nullable=False, default=OrgMemberRole.MEMBER.value, server_default="member"
    )


class Role(Base):
    """A role a customer company is hiring for. Its job is a hosted `jobs` row."""

    __tablename__ = "roles"
    __table_args__ = (
        enum_check("status", RoleStatus),
        Index("ix_roles_organization_id_status", "organization_id", "status"),
        Index("ix_roles_job_id", "job_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str | None] = mapped_column(Text)
    raw_description: Mapped[str] = mapped_column(Text, nullable=False)
    structured_role: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # a JobData dump
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=RoleStatus.DRAFT.value, server_default="draft"
    )


class ShortlistStatus(StrEnum):  # P3-S2
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ShortlistVerdict(StrEnum):  # P3-S2
    INTERESTED = "interested"
    NOT_A_FIT = "not_a_fit"


class Shortlist(Base):
    __tablename__ = "shortlists"
    __table_args__ = (
        Index("ix_shortlists_role_id_created_at", "role_id", "created_at"),
        enum_check("status", ShortlistStatus),  # P3-S2
    )

    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("match_runs.id", ondelete="SET NULL")
    )
    entries: Mapped[list[uuid.UUID]] = mapped_column(  # match ids, best first
        ARRAY(Uuid), nullable=False, server_default="{}"
    )
    # --- added by P3-S2 (migration p3s2_roles) --------------------------------------
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued", server_default="queued"
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    counts: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the run's FunnelCounts


class Introduction(Base):
    """Contact details are readable only when status is `accepted`."""

    __tablename__ = "introductions"
    __table_args__ = (
        enum_check("status", IntroductionStatus),
        # P3-S3: one OPEN request per pair (closed ones stay as history).
        Index(
            "uq_introductions_role_id_profile_id",
            "role_id",
            "profile_id",
            unique=True,
            postgresql_where=text("status = 'requested'"),
        ),
        Index("ix_introductions_profile_id_status", "profile_id", "status"),
        Index("ix_introductions_status_expires_at", "status", "expires_at"),  # P3-S3
    )

    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
    )
    # P3-S3: NULL after the person deletes their account (an accepted
    # introduction survives anonymised, B39).
    profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="SET NULL")
    )
    match_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("matches.id", ondelete="SET NULL")
    )
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=IntroductionStatus.REQUESTED.value,
        server_default="requested",
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # --- P3-S3 ---
    note: Mapped[str | None] = mapped_column(Text)  # the member's note to the person
    decline_reason: Mapped[str | None] = mapped_column(Text)  # never shown to the company
    # When both sides were introduced; the 12-month rule in the fee terms counts from it.
    introduced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A request closed because the person hid, blocked or left; invisible to the company.
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_reason: Mapped[str | None] = mapped_column(String(32))
    # The person asked to be shown to this role again after a decline or no reply.
    show_again_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Hire(Base):
    """Money amounts are whole units of `currency` (base salary only)."""

    __tablename__ = "hires"
    __table_args__ = (
        enum_check("status", HireStatus),
        Index("uq_hires_introduction_id", "introduction_id", unique=True),
    )

    # P3-S5: nullable, so the hire survives the candidate's account deletion (B39).
    introduction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("introductions.id", ondelete="RESTRICT")
    )
    offer_signed_date: Mapped[date | None] = mapped_column(Date)
    start_date: Mapped[date | None] = mapped_column(Date)
    base_salary: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    fee_amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    invoice_due_date: Mapped[date | None] = mapped_column(Date)
    refund_deadline: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=HireStatus.REPORTED.value, server_default="reported"
    )
    notes: Mapped[str | None] = mapped_column(Text)
    # P3-S5: what invoicing needs without the introduction, and the report.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="RESTRICT"), index=True
    )
    role_title: Mapped[str | None] = mapped_column(Text)  # the introduced role
    hired_role_title: Mapped[str | None] = mapped_column(Text)  # when hired into another
    introduced_on: Mapped[date | None] = mapped_column(Date)  # the fee-carrying introduction
    reported_on: Mapped[date | None] = mapped_column(Date)
    reported_late: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    reported_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # plain id
    paid_on: Mapped[date | None] = mapped_column(Date)
    closed_reason: Mapped[str | None] = mapped_column(Text)  # why refunded, waived or void
    anonymised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ShortlistFeedback(Base):
    """P3-S2. A member's verdict on one person for one role. Never shown to the person."""

    __tablename__ = "shortlist_feedback"
    __table_args__ = (
        enum_check("verdict", ShortlistVerdict),
        Index("uq_shortlist_feedback_role_id_profile_id", "role_id", "profile_id", unique=True),
        Index("ix_shortlist_feedback_profile_id", "profile_id"),
    )

    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    match_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("matches.id", ondelete="SET NULL")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    verdict: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)


# P3-S1: the invitations table lives with the orgs subpackage.
# P3-S6: stored company explanations live with the explain subpackage.
from app.companies.explain.models import CompanyExplanationRow  # noqa: E402

# P3-S5: invoices, ledger, refunds and prior-contact claims live with hires.
from app.companies.hires.models import (  # noqa: E402
    HireInvoice,
    HireLedgerEntry,
    HireRefundRequest,
    InvoiceSequence,
    PriorContactClaim,
)
from app.companies.orgs.models import OrgInvitation  # noqa: E402

__all__ = [
    "CompanyExplanationRow",
    "Hire",
    "HireInvoice",
    "HireLedgerEntry",
    "HireRefundRequest",
    "Introduction",
    "InvoiceSequence",
    "OrgInvitation",
    "OrgMember",
    "Organization",
    "PriorContactClaim",
    "Role",
    "Shortlist",
    "ShortlistFeedback",
]
