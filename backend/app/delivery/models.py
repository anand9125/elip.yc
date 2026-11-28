"""Delivery tables: digests, notifications, tailored resumes, applications."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import (
    ApplicationChannel,
    ApplicationStatus,
    DigestStatus,
    TailoredResumeStatus,
)
from app.core.db import Base, enum_check


class Digest(Base):
    __tablename__ = "digests"
    __table_args__ = (
        enum_check("status", DigestStatus),
        Index("uq_digests_profile_id_digest_date", "profile_id", "digest_date", unique=True),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    digest_date: Mapped[date] = mapped_column(Date, nullable=False)  # the person's local date
    match_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid), nullable=False, server_default="{}"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_id_read_at", "user_id", "read_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)  # "digest", "introduction"
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TailoredResume(Base):
    __tablename__ = "tailored_resumes"
    __table_args__ = (
        enum_check("status", TailoredResumeStatus),
        Index("ix_tailored_resumes_profile_id_job_id", "profile_id", "job_id"),
        # Added by P2-S3: one undecided draft per (profile, job).
        Index(
            "uq_tailored_resumes_open_draft",
            "profile_id",
            "job_id",
            unique=True,
            postgresql_where=text("status = 'draft'"),
        ),
        CheckConstraint(
            "draft_status IN ('pending', 'running', 'done', 'failed')", name="draft_status_valid"
        ),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    base_resume_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("resumes.id", ondelete="SET NULL")
    )
    # A list of {section, before, after, reason}.
    edits: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=TailoredResumeStatus.DRAFT.value, server_default="draft"
    )
    file_key: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Added by P2-S3: the drafting task's state and what grounding dropped.
    draft_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default="pending"
    )
    draft_error: Mapped[str | None] = mapped_column(Text)
    dropped_edits: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    prompt_version: Mapped[str | None] = mapped_column(String(64))


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        enum_check("channel", ApplicationChannel),
        enum_check("status", ApplicationStatus),
        Index("uq_applications_profile_id_job_id", "profile_id", "job_id", unique=True),
        Index("ix_applications_job_id", "job_id"),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    tailored_resume_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("tailored_resumes.id", ondelete="SET NULL")
    )
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ApplicationStatus.DRAFT.value, server_default="draft"
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
