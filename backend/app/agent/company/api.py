"""HTTP routes for the company agent, under ``/api/agent/company``.

Every route needs a signed-in user who is a member of an approved organization
(``require_member``: 404 when not a member, 403 ``organization_pending`` while
the organization waits for approval). Another user's conversation is a 404.
Cookie writes need ``X-CSRF-Token`` like the rest of the API.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import events
from app.agent.company import conversations as service
from app.agent.company.conversations import CompanyConversationView
from app.agent.company.models import CompanyConversation
from app.agent.store import MessageView
from app.core import quotas
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session

# Mounted inside the agent router (prefix ``/agent``), so the full prefix is /api/agent/company.
router = APIRouter(prefix="/company", tags=["company_agent"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
User = Annotated[CurrentUser, Depends(get_current_user)]


class CreateConversation(BaseModel):
    organization_id: uuid.UUID | None = None  # default: the member's organization
    role_id: uuid.UUID | None = None


class PostMessage(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class ConversationList(BaseModel):
    items: list[CompanyConversationView]


class MessageList(BaseModel):
    items: list[MessageView]


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
async def company_create_conversation(
    session: Session, user: User, body: CreateConversation | None = None
) -> CompanyConversationView:
    body = body or CreateConversation()
    return await service.create_conversation(session, user, body.organization_id, body.role_id)


@router.get("/conversations")
async def company_list_conversations(
    session: Session, user: User, organization_id: uuid.UUID | None = None
) -> ConversationList:
    return ConversationList(items=await service.list_conversations(session, user, organization_id))


@router.get("/conversations/{conversation_id}")
async def company_get_conversation(
    session: Session, user: User, conversation_id: uuid.UUID
) -> CompanyConversationView:
    return await service.get_conversation(session, user, conversation_id)


@router.get("/conversations/{conversation_id}/messages")
async def company_list_messages(
    session: Session, user: User, conversation_id: uuid.UUID
) -> MessageList:
    return MessageList(items=await service.list_messages(session, user, conversation_id))


@router.post(
    "/conversations/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Server-sent events"}},
)
async def company_post_message(
    session: Session, user: User, conversation_id: uuid.UUID, body: PostMessage
) -> StreamingResponse:
    """Send a message; the reply streams back as server-sent events (P3-S6 report).
    The turn runs on the server whether or not the client stays connected."""
    await service.check_can_post(session, user, conversation_id)
    org_id = await session.scalar(  # L3: the turn counts against the organization
        select(CompanyConversation.organization_id).where(
            CompanyConversation.conversation_id == conversation_id
        )
    )
    await quotas.spend(session, "company_chat_turn", organization_id=org_id)
    await session.commit()
    turn = service.start_turn(user, conversation_id, body.content)

    async def stream() -> AsyncIterator[str]:
        async for event in turn.events():
            yield events.encode(event)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
