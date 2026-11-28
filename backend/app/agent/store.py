"""Conversations and messages: reading and writing the agent's tables."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import Conversation, MemoryEvent, Message
from app.contracts import ConversationSide, ConversationSubjectKind, MessageRole
from app.core.auth import CurrentUser, ensure_owned

TITLE_CHARS = 80
HISTORY_MESSAGES = 60


class ConversationView(BaseModel):
    id: uuid.UUID
    title: str | None
    profile_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class MemoryNote(BaseModel):
    """What memory did with one user message, rebuilt from ``memory_events``."""

    learned: list[str]
    created: list[uuid.UUID]
    closed: list[uuid.UUID]


class MessageView(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    role: MessageRole
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    tool_results: list[dict[str, Any]] | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    created_at: datetime
    # On a user message that memory has read: what it stored. None otherwise.
    memory_update: MemoryNote | None = None


def conversation_view(row: Conversation) -> ConversationView:
    return ConversationView(
        id=row.id,
        title=row.title,
        profile_id=row.subject_id if row.subject_kind == ConversationSubjectKind.PROFILE else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def message_view(row: Message, memory: MemoryNote | None = None) -> MessageView:
    return MessageView(
        id=row.id,
        conversation_id=row.conversation_id,
        role=MessageRole(row.role),
        content=row.content,
        tool_calls=row.tool_calls,
        tool_results=row.tool_results,
        input_tokens=row.input_tokens,
        output_tokens=row.output_tokens,
        created_at=row.created_at,
        memory_update=memory,
    )


async def create(
    session: AsyncSession, user_id: uuid.UUID, profile_id: uuid.UUID | None
) -> Conversation:
    row = Conversation(
        user_id=user_id,
        side=ConversationSide.CANDIDATE.value,
        subject_kind=ConversationSubjectKind.PROFILE.value if profile_id else None,
        subject_id=profile_id,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row


async def list_for_user(session: AsyncSession, user_id: uuid.UUID) -> list[Conversation]:
    return list(
        await session.scalars(
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.side == ConversationSide.CANDIDATE.value,
            )
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        )
    )


async def get_owned(
    session: AsyncSession, user: CurrentUser, conversation_id: uuid.UUID
) -> Conversation:
    """The user's candidate conversation; 404 otherwise (also for another user's, and,
    since P3-S6, for a company conversation, which has its own routes)."""
    row = await session.get(Conversation, conversation_id)
    if row is not None and row.side != ConversationSide.CANDIDATE.value:
        row = None
    return ensure_owned(user, row)


async def messages(
    session: AsyncSession, conversation_id: uuid.UUID, *, limit: int | None = None
) -> list[Message]:
    """Oldest first. With ``limit``, the most recent ``limit`` messages."""
    query = select(Message).where(Message.conversation_id == conversation_id)
    if limit is None:
        return list(await session.scalars(query.order_by(Message.created_at, Message.id)))
    recent = list(
        await session.scalars(
            query.order_by(Message.created_at.desc(), Message.id.desc()).limit(limit)
        )
    )
    return recent[::-1]


async def add_message(
    session: AsyncSession,
    conversation_id: uuid.UUID,
    role: MessageRole,
    content: str,
    *,
    message_id: uuid.UUID | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    tool_results: list[dict[str, Any]] | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    attachments: list[dict[str, Any]] | None = None,
) -> Message:
    row = Message(
        conversation_id=conversation_id,
        role=role.value,
        content=content,
        tool_calls=tool_calls,
        tool_results=tool_results,
        attachments=attachments,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    if message_id is not None:
        row.id = message_id
    session.add(row)
    await session.flush()
    return row


def title_from(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= TITLE_CHARS else text[: TITLE_CHARS - 1].rstrip() + "…"


async def memory_notes(
    session: AsyncSession, conversation_id: uuid.UUID
) -> dict[uuid.UUID, MemoryNote]:
    """Per user message id: the memory events written for it, in order."""
    rows = await session.scalars(
        select(MemoryEvent)
        .where(MemoryEvent.conversation_id == conversation_id, MemoryEvent.message_id.is_not(None))
        .order_by(MemoryEvent.created_at, MemoryEvent.id)
    )
    notes: dict[uuid.UUID, MemoryNote] = {}
    for row in rows:
        assert row.message_id is not None
        note = notes.setdefault(row.message_id, MemoryNote(learned=[], created=[], closed=[]))
        if row.learned:
            note.learned.append(row.learned)
        note.created.extend(row.created_preference_ids or [])
        note.closed.extend(row.closed_preference_ids or [])
    return notes
