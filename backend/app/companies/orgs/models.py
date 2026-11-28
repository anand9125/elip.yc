"""Invitations to join an organization.

``invited_by`` and ``accepted_by`` are plain ids, not foreign keys: an
invitation is the organization's record, and the person's link is removed by
``orgs.service.delete_for_user`` (by id and by email).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class OrgInvitation(Base):
    __tablename__ = "org_invitations"
    __table_args__ = (
        Index("ix_org_invitations_organization_id", "organization_id"),
        Index("ix_org_invitations_email", "email"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)  # lower case
    invited_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
