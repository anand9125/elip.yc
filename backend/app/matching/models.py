"""Matching tables: runs, matches, their history and feedback."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import (
    MatchFeedbackAction,
    MatchLabel,
    MatchStatus,
    MatchSubjectKind,
    MatchTrigger,
    TrackerStage,
)
from app.core.db import Base, enum_check


class MatchRun(Base):
    __tablename__ = "match_runs"
    __table_args__ = (
        enum_check("subject_kind", MatchSubjectKind),
        enum_check("trigger", MatchTrigger),
        Index("ix_match_runs_subject", "subject_kind", "subject_id", "created_at"),
    )

    subject_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)  # a profile or a job
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    # Hash of the inputs (profile, preferences, candidate set); equal hash => skip.
    input_hash: Mapped[str | None] = mapped_column(String(64))
    skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    counts: Mapped[dict[str, Any]] = mapped_column(  # a FunnelCounts dump
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, server_default=text("0")
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        enum_check("status", MatchStatus),
        enum_check("label", MatchLabel),
        Index("uq_matches_profile_id_job_id", "profile_id", "job_id", unique=True),
        Index("ix_matches_profile_id_status", "profile_id", "status"),
        Index("ix_matches_job_id_status", "job_id", "status"),
        Index("ix_matches_run_id", "run_id"),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("match_runs.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str | None] = mapped_column(String(32))
    score: Mapped[float | None] = mapped_column(Float)
    headline_reason: Mapped[str] = mapped_column(Text, nullable=False)
    reasons: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    gaps: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    to_check: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    appeal: Mapped[str | None] = mapped_column(Text)
    ruled_out_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("preferences.id", ondelete="SET NULL")
    )
    ruled_out_reason: Mapped[str | None] = mapped_column(Text)
    # What the judge saw. Same hashes on the next run => reuse, no judge call.
    judged_profile_hash: Mapped[str | None] = mapped_column(String(64))
    judged_job_hash: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class MatchHistory(Base):
    """The previous version of a match, copied here before a run updates it."""

    __tablename__ = "match_history"
    __table_args__ = (
        enum_check("status", MatchStatus),
        enum_check("label", MatchLabel),
        Index("ix_match_history_match_id_version", "match_id", "version"),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("match_runs.id", ondelete="SET NULL")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str | None] = mapped_column(String(32))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)  # a MatchData dump


class MatchFeedback(Base):
    __tablename__ = "match_feedback"
    __table_args__ = (
        enum_check("action", MatchFeedbackAction),
        Index("ix_match_feedback_match_id", "match_id"),
    )

    match_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("matches.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)


class TrackedApplication(Base):
    """A job the person added to their Tracker by hand: one we did not find for them."""

    __tablename__ = "tracked_applications"
    __table_args__ = (
        enum_check("stage", TrackerStage),
        Index("ix_tracked_applications_user_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    company: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str | None] = mapped_column(String(2000))
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    # When it last changed column, for "Applied today" on the card.
    stage_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
