"""The audit log: who changed what, with the before and after."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_entity", "entity_type", "entity_id"),
        Index("ix_audit_log_action_created_at", "action", "created_at"),
    )

    # NULL actor means the system (a background task) did it.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)  # "preference.closed"
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)  # table name
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    entity_key: Mapped[str | None] = mapped_column(Text)  # for entities without a uuid
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    request_id: Mapped[str | None] = mapped_column(String(64))
