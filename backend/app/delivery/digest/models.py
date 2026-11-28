"""Per-person digest settings and the scheduler's bookkeeping."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class DigestSettings(Base):
    """One row per profile. Created by the scheduler for every profile that has none."""

    __tablename__ = "digest_settings"
    __table_args__ = (
        CheckConstraint("hour >= 0 AND hour <= 23", name="hour_valid"),
        Index("uq_digest_settings_profile_id", "profile_id", unique=True),
        Index("ix_digest_settings_enabled_next_due_at", "enabled", "next_due_at"),
    )

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    hour: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("7"))
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="UTC")
    # The next moment (UTC) the scheduler should enqueue this person's digest.
    next_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The local date of the last digest enqueued: never enqueue the same date twice.
    last_enqueued_date: Mapped[date | None] = mapped_column(Date)
