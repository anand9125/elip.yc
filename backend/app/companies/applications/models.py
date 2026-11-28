"""P3-S4: applications to hosted roles, as the company receives them.

One row per (person, role). The resume the person chose is copied at apply
time (``file_key``), so the company always reads exactly what was sent, and a
later edit to the person's resume never changes it.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, enum_check


class ApplicationState(StrEnum):
    SUBMITTED = "submitted"
    WITHDRAWN = "withdrawn"


class ReviewStatus(StrEnum):
    """What the company says it is doing with the application."""

    NEW = "new"
    REVIEWING = "reviewing"
    INTERVIEW = "interview"
    REJECTED = "rejected"
    OFFER = "offer"


class ResumeSource(StrEnum):
    TAILORED = "tailored"
    PRIMARY = "primary"


class RoleApplication(Base):
    __tablename__ = "role_applications"
    __table_args__ = (
        enum_check("state", ApplicationState),
        enum_check("review_status", ReviewStatus),
        enum_check("resume_source", ResumeSource),
        # One application per (person, job). NULL after account deletion.
        Index(
            "uq_role_applications_profile_id_job_id",
            "profile_id",
            "job_id",
            unique=True,
            postgresql_where=text("profile_id IS NOT NULL"),
        ),
        Index("ix_role_applications_role_id_state", "role_id", "state"),
        Index("ix_role_applications_organization_id", "organization_id"),
    )

    role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="CASCADE"), nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="SET NULL")
    )
    introduction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("introductions.id", ondelete="SET NULL")
    )
    # True when this application made the introduction (not an earlier request).
    made_introduction: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ApplicationState.SUBMITTED.value
    )
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ReviewStatus.NEW.value, server_default="new"
    )
    resume_source: Mapped[str] = mapped_column(String(32), nullable=False)
    tailored_resume_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tailored_resumes.id", ondelete="SET NULL")
    )
    file_key: Mapped[str | None] = mapped_column(Text)
    file_name: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str | None] = mapped_column(String(200))
    consent_text: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    review_status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_status_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_reason: Mapped[str | None] = mapped_column(String(32))  # "person" | "deleted"
