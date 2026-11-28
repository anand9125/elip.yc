"""HTTP routes for the `agent` module. Mounted at `/api/agent` by `app.main`.

Auth, CSRF and ownership work as in the rest of the API: every route needs a
signed-in user (cookie writes need ``X-CSRF-Token``), and another user's
conversation is a 404.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import conversations as service
from app.agent import events
from app.agent.store import ConversationView, MessageView
from app.core import quotas
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session

router = APIRouter(prefix="/agent", tags=["agent"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
User = Annotated[CurrentUser, Depends(get_current_user)]


class PostMessage(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class ConversationList(BaseModel):
    items: list[ConversationView]


class MessageList(BaseModel):
    items: list[MessageView]


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
async def create_conversation(session: Session, user: User) -> ConversationView:
    return await service.create_conversation(session, user)


@router.get("/conversations")
async def list_conversations(session: Session, user: User) -> ConversationList:
    return ConversationList(items=await service.list_conversations(session, user))


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    session: Session, user: User, conversation_id: uuid.UUID
) -> ConversationView:
    return await service.get_conversation(session, user, conversation_id)


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(session: Session, user: User, conversation_id: uuid.UUID) -> MessageList:
    return MessageList(items=await service.list_messages(session, user, conversation_id))


@router.post(
    "/conversations/{conversation_id}/messages",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Server-sent events"}},
)
async def post_message(
    session: Session, user: User, conversation_id: uuid.UUID, body: PostMessage
) -> StreamingResponse:
    """Send a message. The reply streams back as server-sent events (see the P2-S6 report).

    The turn runs on the server whether or not the client stays connected;
    a dropped connection loses nothing, and the stored reply can be read
    from ``GET .../messages``.
    """
    await service.check_can_post(session, user, conversation_id)
    await quotas.spend(session, "chat_turn", user_id=user.id)  # L3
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


# P3-S6: the company agent, under /api/agent/company.
from app.agent.company.api import router as _company_router  # noqa: E402

router.include_router(_company_router)
