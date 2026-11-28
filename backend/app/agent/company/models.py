"""P3-S6. A company conversation's organization and (optional) role.

The ``conversations`` row has ``side = "company"``; this row says which
organization it acts for, so every tool and every read can check it.
"""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, Index, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class CompanyConversation(Base):
    __tablename__ = "company_conversations"
    __table_args__ = (
        Index("uq_company_conversations_conversation_id", "conversation_id", unique=True),
        Index("ix_company_conversations_organization_id", "organization_id"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    role_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="SET NULL")
    )
