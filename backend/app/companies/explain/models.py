"""P3-S6. Stored company explanations, one per (role, person), with the versions they
were built from so a change on either side rebuilds them."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class CompanyExplanationRow(Base):
    __tablename__ = "company_explanations"
    __table_args__ = (
        Index("uq_company_explanations_role_id_profile_id", "role_id", "profile_id", unique=True),
        Index("ix_company_explanations_profile_id", "profile_id"),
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
    person_version: Mapped[str] = mapped_column(String(64), nullable=False)
    role_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    explanation: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
