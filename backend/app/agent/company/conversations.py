"""Company conversations and turns: what the ``/api/agent/company`` routes call.

Built on the candidate agent's pieces: the loop (:mod:`app.agent.loop`), the
message store (:mod:`app.agent.store`), the stream events
(:mod:`app.agent.events`) and the gateway's tool calling. What differs:

* the conversation has ``side = "company"`` and a ``company_conversations``
  row naming its organization and (optionally) its role;
* membership is checked with ``require_member`` when the conversation is
  created, read, and on every message (an organization that loses its
  approval, or a member who leaves, cannot go on);
* there is no memory pass, so there is no ``memory_update`` event;
* introduction emails are sent only after the round that requested them is
  committed.

Stream events, in order: ``message_start`` once; ``text_delta`` /
``tool_call`` / ``tool_result`` as they happen; ``error`` at most once;
``message_end`` always last. Shapes are the candidate agent's
(:mod:`app.agent.events`).
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import events, loop, store
from app.agent.company.models import CompanyConversation
from app.agent.company.toolbox import DbCompanyToolBox
from app.agent.models import Conversation
from app.agent.store import MessageView
from app.agent.toolbox import ToolOutcome
from app.companies.access import Membership, require_member
from app.contracts import ConversationSide, ConversationSubjectKind, MessageRole
from app.core.auth import CurrentUser
from app.core.db import session_scope
from app.core.errors import ConflictError, NotFoundError
from app.core.ids import uuid7
from app.llm import prompts
from app.llm.errors import LlmError
from app.llm.tools import TextDelta, ToolCall

logger = logging.getLogger(__name__)

PROMPT_ROOT = Path(__file__).resolve().parents[1]  # app/agent -> prompts in company/
PROMPT_MODULE = "company"
PROMPT_NAME = "company"
PURPOSE = "agent.company_turn"

_running: dict[uuid.UUID, CompanyTurn] = {}
_tasks: set[asyncio.Task[None]] = set()


def load_prompt(version: int | None = None) -> prompts.Prompt:
    return prompts.load(PROMPT_MODULE, PROMPT_NAME, version, root=PROMPT_ROOT)


class CompanyConversationView(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    role_id: uuid.UUID | None
    title: str | None
    created_at: datetime
    updated_at: datetime


def _view(conv: Conversation, link: CompanyConversation) -> CompanyConversationView:
    return CompanyConversationView(
        id=conv.id,
        organization_id=link.organization_id,
        role_id=link.role_id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


# --- conversations -----------------------------------------------------------------


async def _owned(
    session: AsyncSession, user: CurrentUser, conversation_id: uuid.UUID
) -> tuple[Conversation, CompanyConversation, Membership]:
    """The user's company conversation and a fresh membership check; 404 otherwise."""
    conv = await session.get(Conversation, conversation_id)
    link = await session.scalar(
        select(CompanyConversation).where(CompanyConversation.conversation_id == conversation_id)
    )
    if (
        conv is None
        or link is None
        or conv.user_id != user.id
        or conv.side != ConversationSide.COMPANY.value
    ):
        raise NotFoundError("No such conversation.")
    member = await require_member(session, user, link.organization_id)
    return conv, link, member


async def create_conversation(
    session: AsyncSession,
    user: CurrentUser,
    organization_id: uuid.UUID | None,
    role_id: uuid.UUID | None,
) -> CompanyConversationView:
    """A new company conversation for the member's organization (or the one given),
    optionally about one of its roles."""
    from app.companies.roles import service as roles

    if role_id is not None:
        organization_id = await roles.role_organization(session, role_id)
    member = await require_member(session, user, organization_id)
    if role_id is not None:
        await roles.get_role_row(session, member, role_id)
    conv = Conversation(
        user_id=user.id,
        side=ConversationSide.COMPANY.value,
        subject_kind=ConversationSubjectKind.ROLE.value if role_id else None,
        subject_id=role_id,
    )
    session.add(conv)
    await session.flush()
    link = CompanyConversation(
        conversation_id=conv.id, organization_id=member.organization_id, role_id=role_id
    )
    session.add(link)
    await session.flush()
    await session.refresh(conv)
    return _view(conv, link)


async def list_conversations(
    session: AsyncSession, user: CurrentUser, organization_id: uuid.UUID | None
) -> list[CompanyConversationView]:
    member = await require_member(session, user, organization_id)
    rows = await session.execute(
        select(Conversation, CompanyConversation)
        .join(CompanyConversation, CompanyConversation.conversation_id == Conversation.id)
        .where(
            Conversation.user_id == user.id,
            Conversation.side == ConversationSide.COMPANY.value,
            CompanyConversation.organization_id == member.organization_id,
        )
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [_view(c, link) for c, link in rows.tuples()]


async def get_conversation(
    session: AsyncSession, user: CurrentUser, conversation_id: uuid.UUID
) -> CompanyConversationView:
    conv, link, _ = await _owned(session, user, conversation_id)
    return _view(conv, link)


async def list_messages(
    session: AsyncSession, user: CurrentUser, conversation_id: uuid.UUID
) -> list[MessageView]:
    await _owned(session, user, conversation_id)
    return [store.message_view(m) for m in await store.messages(session, conversation_id)]


# --- turns -------------------------------------------------------------------------


@dataclass
class CompanyTurn:
    conversation_id: uuid.UUID
    user: CurrentUser
    text: str
    user_message_id: uuid.UUID = field(default_factory=uuid7)
    message_id: uuid.UUID = field(default_factory=uuid7)
    queue: asyncio.Queue[dict[str, Any] | None] = field(default_factory=asyncio.Queue)
    task: asyncio.Task[None] | None = None

    def emit(self, event: dict[str, Any]) -> None:
        self.queue.put_nowait(event)

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        while True:
            event = await self.queue.get()
            if event is None:
                return
            yield event

    async def wait(self) -> None:
        if self.task is not None:
            await asyncio.shield(self.task)


async def check_can_post(
    session: AsyncSession, user: CurrentUser, conversation_id: uuid.UUID
) -> None:
    """404 when not the user's (or no longer a member), 403 when the organization is not
    approved, 409 while a turn is running."""
    await _owned(session, user, conversation_id)
    if conversation_id in _running:
        raise ConflictError("The agent is still answering the last message.")


def start_turn(user: CurrentUser, conversation_id: uuid.UUID, text: str) -> CompanyTurn:
    """Start a turn in the background. Call :func:`check_can_post` first."""
    if conversation_id in _running:
        raise ConflictError("The agent is still answering the last message.")
    turn = CompanyTurn(conversation_id, user, text)
    _running[conversation_id] = turn
    task = asyncio.create_task(_run(turn), name=f"company-turn-{conversation_id}")
    turn.task = task
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return turn


async def _run(turn: CompanyTurn) -> None:
    try:
        async with session_scope() as session:
            await _turn(session, turn)
    except Exception:
        logger.exception(
            "company turn crashed", extra={"conversation_id": str(turn.conversation_id)}
        )
        turn.emit(events.error("internal_error", "Something went wrong. Please try again."))
        turn.emit(events.message_end(turn.message_id, "error", 0, 0))
    finally:
        _running.pop(turn.conversation_id, None)
        turn.queue.put_nowait(None)


async def context_text(session: AsyncSession, member: Membership, role_id: uuid.UUID | None) -> str:
    from app.companies.roles import service as roles

    lines: list[str] = []
    if role_id is None:
        lines.append("No role yet in this conversation.")
    else:
        row = await roles.get_role_row(session, member, role_id)
        f = roles.fields_of(row)
        lines.append(
            f"This conversation is about the role {f.title or '(untitled draft)'} "
            f"(status: {row.status}). Leave role_id out of tool calls to use it."
        )
    others = await roles.list_roles(session, member)
    if others:
        lines.append(f"The organization has {len(others)} role(s); `list_roles` shows them.")
    return "\n".join(lines)


async def system_prompt(
    session: AsyncSession, member: Membership, role_id: uuid.UUID | None
) -> tuple[str, str]:
    from app.companies.orgs import service as orgs_service

    org = await orgs_service.get_organization(session, member.organization_id)
    prompt = load_prompt()
    text = prompt.render(
        organization=org.name,
        today=datetime.now(UTC).date().isoformat(),
        context=await context_text(session, member, role_id),
    )
    return text, prompt.version_tag


def _call_json(call: Any) -> dict[str, Any]:
    return {"call_id": call.call_id, "name": call.name, "arguments": call.arguments}


def _result_json(result: loop.ToolResultEvent) -> dict[str, Any]:
    return {"call_id": result.call.call_id, "name": result.call.name, **result.outcome.as_json()}


class _Savepointed:
    """Each tool in a savepoint, so a failed tool cannot break the turn's session."""

    def __init__(self, inner: DbCompanyToolBox, session: AsyncSession) -> None:
        self._inner, self._session = inner, session

    def specs(self) -> list[Any]:
        return self._inner.specs()

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        savepoint = await self._session.begin_nested()
        sent = len(self._inner.emails)
        try:
            outcome = await self._inner.run(name, arguments)
        except BaseException:
            await savepoint.rollback()
            raise
        if outcome.ok:
            await savepoint.commit()
        else:
            await savepoint.rollback()
            del self._inner.emails[sent:]
        return outcome


async def _send(box: DbCompanyToolBox) -> None:
    from app.companies.intros import service as intros

    if box.emails:
        pending, box.emails[:] = list(box.emails), []
        try:
            await intros.send_all(pending)
        except Exception:
            logger.exception("introduction emails failed")


async def _turn(session: AsyncSession, turn: CompanyTurn) -> None:
    conv, link, member = await _owned(session, turn.user, turn.conversation_id)
    history = await store.messages(session, turn.conversation_id, limit=store.HISTORY_MESSAGES)
    await store.add_message(
        session, turn.conversation_id, MessageRole.USER, turn.text, message_id=turn.user_message_id
    )
    if conv.title is None:
        conv.title = store.title_from(turn.text)
    conv.updated_at = datetime.now(UTC)
    await session.commit()
    turn.emit(events.message_start(turn.conversation_id, turn.user_message_id, turn.message_id))

    async def on_role(role_id: uuid.UUID) -> None:
        if link.role_id != role_id:
            link.role_id = role_id
            conv.subject_kind, conv.subject_id = ConversationSubjectKind.ROLE.value, role_id

    prompt_text, version = await system_prompt(session, member, link.role_id)
    box = DbCompanyToolBox(
        session=session, member=member, user_name=turn.user.name, role_id=link.role_id,
        on_role=on_role,
    )  # fmt: skip
    turn_input = loop.TurnInput(
        system_prompt=prompt_text,
        history=loop.history_items(history),
        user_text=turn.text,
        prompt_version=version,
        purpose=PURPOSE,
    )
    spoken = ""
    total_in = total_out = 0
    try:
        async for event in loop.run_turn(turn_input, _Savepointed(box, session)):
            if isinstance(event, TextDelta):
                spoken += event.text
                turn.emit(events.text_delta(event.text))
            elif isinstance(event, ToolCall):
                turn.emit(events.tool_call(event))
            elif isinstance(event, loop.ToolResultEvent):
                turn.emit(events.tool_result(event))
            elif isinstance(event, loop.RoundDone):
                total_in += event.input_tokens
                total_out += event.output_tokens
                if event.calls:
                    await store.add_message(
                        session, turn.conversation_id, MessageRole.ASSISTANT, event.text,
                        tool_calls=[_call_json(c) for c in event.calls],
                        input_tokens=event.input_tokens, output_tokens=event.output_tokens,
                    )  # fmt: skip
                    await store.add_message(
                        session, turn.conversation_id, MessageRole.TOOL, "",
                        tool_results=[_result_json(r) for r in event.results],
                    )  # fmt: skip
                    await session.commit()
                    await _send(box)
                    spoken = ""
            elif isinstance(event, loop.TurnDone):
                await store.add_message(
                    session, turn.conversation_id, MessageRole.ASSISTANT, event.text,
                    message_id=turn.message_id, input_tokens=total_in, output_tokens=total_out,
                )  # fmt: skip
                await session.commit()
                turn.emit(
                    events.message_end(turn.message_id, event.stop_reason, total_in, total_out)
                )
    except LlmError as exc:
        await session.rollback()
        logger.warning("company agent model call failed", extra={"error": str(exc)[:300]})
        await store.add_message(
            session, turn.conversation_id, MessageRole.ASSISTANT, spoken,
            message_id=turn.message_id, input_tokens=total_in, output_tokens=total_out,
        )  # fmt: skip
        await session.commit()
        turn.emit(events.error(exc.code, "The model did not answer. Please try again."))
        turn.emit(events.message_end(turn.message_id, "error", total_in, total_out))


__all__ = [
    "CompanyConversationView",
    "CompanyTurn",
    "check_can_post",
    "create_conversation",
    "get_conversation",
    "list_conversations",
    "list_messages",
    "start_turn",
]
