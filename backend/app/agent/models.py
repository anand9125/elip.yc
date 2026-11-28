"""Agent tables: conversations, messages and the audit trail of memory."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import ConversationSide, ConversationSubjectKind, MessageRole
from app.core.db import Base, enum_check


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        enum_check("side", ConversationSide),
        enum_check("subject_kind", ConversationSubjectKind),
        Index("ix_conversations_user_id_updated_at", "user_id", "updated_at"),
        Index("ix_conversations_subject", "subject_kind", "subject_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    side: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_kind: Mapped[str | None] = mapped_column(String(32))  # profile or role
    subject_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)  # profiles.id or roles.id
    title: Mapped[str | None] = mapped_column(Text)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        enum_check("role", MessageRole),
        Index("ix_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    tool_calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    tool_results: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    attachments: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)


class MemoryEvent(Base):
    """What the agent learned from a message, and which preference rows changed."""

    __tablename__ = "memory_events"
    __table_args__ = (Index("ix_memory_events_conversation_id", "conversation_id"),)

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL")
    )
    learned: Mapped[str] = mapped_column(Text, nullable=False)
    created_preference_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid), nullable=False, server_default="{}"
    )
    closed_preference_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid), nullable=False, server_default="{}"
    )
