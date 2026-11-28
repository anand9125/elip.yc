"""The company agent's part of a person's data (B37).

Conversations and messages are already exported and deleted by
``app.agent.service`` (they are the user's rows, whatever the side). This adds
the ``company_conversations`` rows that say which organization and role each
company conversation was for.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.company.models import CompanyConversation
from app.agent.models import Conversation
from app.core import userdata


def _theirs(user_id: uuid.UUID) -> Any:
    return select(Conversation.id).where(Conversation.user_id == user_id)


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    return {
        "company_conversations": await userdata.rows(
            session,
            select(CompanyConversation)
            .where(CompanyConversation.conversation_id.in_(_theirs(user_id)))
            .order_by(CompanyConversation.created_at),
        )
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    out = userdata.Deletion()
    ids = select(CompanyConversation.id).where(
        CompanyConversation.conversation_id.in_(_theirs(user_id))
    )
    out.entity_ids += list(await session.scalars(ids))
    await session.execute(
        delete(CompanyConversation).where(CompanyConversation.conversation_id.in_(_theirs(user_id)))
    )
    return out
