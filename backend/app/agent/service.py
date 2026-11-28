"""The public interface of the `agent` module.

The HTTP routes use ``app.agent.conversations``. Other modules call only the
functions here: ``export_for_user`` and ``delete_for_user`` (B37) cover
conversations, their messages and the memory events.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import Conversation, MemoryEvent, Message
from app.core import userdata


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """``conversations``, each with its ``messages`` and ``memory_events``."""
    conversations = (
        await session.scalars(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.created_at)
        )
    ).all()
    out = []
    for conv in conversations:
        out.append(
            {
                **userdata.row(conv),
                "messages": await userdata.rows(
                    session,
                    select(Message)
                    .where(Message.conversation_id == conv.id)
                    .order_by(Message.created_at),
                ),
                "memory_events": await userdata.rows(
                    session,
                    select(MemoryEvent)
                    .where(MemoryEvent.conversation_id == conv.id)
                    .order_by(MemoryEvent.created_at),
                ),
            }
        )
    from app.agent.company import service as company_service  # P3-S6

    return {"conversations": out, **await company_service.export_for_user(session, user_id)}


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Delete the person's conversations; messages and memory events go with them."""
    from app.agent.company import service as company_service  # P3-S6

    out = userdata.Deletion()
    out.add(await company_service.delete_for_user(session, user_id))
    conv_ids = select(Conversation.id).where(Conversation.user_id == user_id)
    out.entity_ids += list(await session.scalars(conv_ids))
    await session.execute(delete(MemoryEvent).where(MemoryEvent.conversation_id.in_(conv_ids)))
    await session.execute(delete(Message).where(Message.conversation_id.in_(conv_ids)))
    await session.execute(delete(Conversation).where(Conversation.user_id == user_id))
    return out
