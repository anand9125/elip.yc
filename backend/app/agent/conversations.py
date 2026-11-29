"""Candidate conversations and turns: what the `/api/agent` routes call.

No other module calls the agent yet, so `service.py` stays empty (contract test).

A turn (one user message and the agent's reply) runs in its own asyncio task
with its own database session, not in the HTTP request. The request only
reads the events from a queue. If the client goes away, the task carries on,
and the reply, the tool calls and their results are stored all the same.

Stream events, in order (each is one JSON object with a ``type``)::

    message_start   once
    memory_update   once (memory runs on every user message)
    text_delta / tool_call / tool_result   any number, as they happen
    error           at most once, when the turn failed
    message_end     once, always last

The exact JSON of each is in the P2-S6 report and in :mod:`app.agent.events`.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import events, loop, ports, store
from app.agent.models import Conversation
from app.agent.store import ConversationView, MessageView
from app.agent.toolbox import DbToolBox, ToolBox
from app.contracts import MessageRole
from app.core.auth import CurrentUser
from app.core.db import session_scope
from app.core.errors import AppError, ConflictError
from app.core.ids import uuid7
from app.llm import prompts
from app.llm.errors import LlmError
from app.llm.tools import TextDelta, ToolCall
from app.people import service as people_service

logger = logging.getLogger(__name__)

PROMPT_MODULE = "agent"
PROMPT_NAME = "candidate"
MEMORY_RECENT = 8

_running: dict[uuid.UUID, Turn] = {}
_tasks: set[asyncio.Task[None]] = set()


# --- conversations -----------------------------------------------------------------


async def create_conversation(session: AsyncSession, user: CurrentUser) -> ConversationView:
    """A new candidate conversation, tied to the user's profile when they have one."""
    profile = await people_service.get_profile_for_user(session, user.id)
    row = await store.create(session, user.id, profile.id if profile else None)
    return store.conversation_view(row)


async def list_conversations(session: AsyncSession, user: CurrentUser) -> list[ConversationView]:
    return [store.conversation_view(r) for r in await store.list_for_user(session, user.id)]


async def get_conversation(
    session: AsyncSession, user: CurrentUser, conversation_id: uuid.UUID
) -> ConversationView:
    return store.conversation_view(await store.get_owned(session, user, conversation_id))


async def list_messages(
    session: AsyncSession, user: CurrentUser, conversation_id: uuid.UUID
) -> list[MessageView]:
    """Every stored message, oldest first, tool calls and results included. 404 if not theirs."""
    await store.get_owned(session, user, conversation_id)
    notes = await store.memory_notes(session, conversation_id)
    return [
        store.message_view(m, notes.get(m.id) if m.role == MessageRole.USER.value else None)
        for m in await store.messages(session, conversation_id)
    ]


# --- turns -------------------------------------------------------------------------


@dataclass
class Turn:
    """A running turn. ``events()`` yields its events; ``task`` finishes on its own."""

    conversation_id: uuid.UUID
    user: CurrentUser
    text: str
    user_message_id: uuid.UUID = field(default_factory=uuid7)
    message_id: uuid.UUID = field(default_factory=uuid7)
    queue: asyncio.Queue[dict[str, Any] | None] = field(default_factory=asyncio.Queue)
    task: asyncio.Task[None] | None = None
    toolbox_factory: Any = None  # tests: (session, user_id, profile_id, memory) -> ToolBox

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
    """Raise 404 when the conversation is not the user's, 409 while a turn is running in it."""
    await store.get_owned(session, user, conversation_id)
    if conversation_id in _running:
        raise ConflictError("The agent is still answering the last message.")


def start_turn(
    user: CurrentUser, conversation_id: uuid.UUID, text: str, *, toolbox_factory: Any = None
) -> Turn:
    """Start a turn in the background. Call :func:`check_can_post` first."""
    if conversation_id in _running:
        raise ConflictError("The agent is still answering the last message.")
    turn = Turn(conversation_id, user, text, toolbox_factory=toolbox_factory)
    _running[conversation_id] = turn
    task = asyncio.create_task(_run(turn), name=f"agent-turn-{conversation_id}")
    turn.task = task
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return turn


async def _run(turn: Turn) -> None:
    try:
        async with session_scope() as session:
            await _turn(session, turn)
    except Exception:
        logger.exception("agent turn crashed", extra={"conversation_id": str(turn.conversation_id)})
        turn.emit(events.error("internal_error", "Something went wrong. Please try again."))
        turn.emit(events.message_end(turn.message_id, "error", 0, 0))
    finally:
        _running.pop(turn.conversation_id, None)
        turn.queue.put_nowait(None)


def _call_json(call: Any) -> dict[str, Any]:
    return {"call_id": call.call_id, "name": call.name, "arguments": call.arguments}


def _result_json(result: loop.ToolResultEvent) -> dict[str, Any]:
    return {"call_id": result.call.call_id, "name": result.call.name, **result.outcome.as_json()}


async def _memory_pass(
    session: AsyncSession,
    turn: Turn,
    profile_id: uuid.UUID | None,
    history: list[Any],
) -> ports.MemoryResult:
    if profile_id is None:
        return ports.MemoryResult(ok=False, error="no profile yet")
    recent = [
        {"role": m.role, "content": m.content}
        for m in history
        if m.role in ("user", "assistant") and m.content
    ][-MEMORY_RECENT:]
    try:
        async with session.begin_nested():
            return await ports.memory().extract_and_apply(
                session,
                profile_id=profile_id,
                conversation_id=turn.conversation_id,
                message_id=turn.user_message_id,
                text=turn.text,
                recent_messages=recent,
            )
    except Exception as exc:
        logger.warning("memory pass failed", extra={"error": str(exc)[:300]})
        message = exc.message if isinstance(exc, AppError) else type(exc).__name__
        return ports.MemoryResult(ok=False, error=message)


def memory_note(result: ports.MemoryResult) -> str:
    if not result.ok:
        return f"Memory did not run on this message ({result.error}). Do not claim you stored anything."
    lines = [f"- learned: {x}" for x in result.learned]
    if result.clarify:
        lines.append(f"- memory needs this answered before it can store it: {result.clarify}")
    return "\n".join(lines) or "Nothing new from this message."


NO_FOLLOWUP = "(none)"
# Kept in the reply's ``attachments`` (unused otherwise): the run this reply reported.
REPORTED = "match_run_reported"


@dataclass(frozen=True)
class Followup:
    note: str = NO_FOLLOWUP
    reported: uuid.UUID | None = None  # set when this note tells a finished result


def _latest_run_id(history: Sequence[Any]) -> uuid.UUID | None:
    """The newest match run a ``find_matches`` call in this conversation started."""
    for message in reversed(history):
        for result in reversed(getattr(message, "tool_results", None) or []):
            if result.get("name") != "find_matches" or not result.get("ok"):
                continue
            try:
                return uuid.UUID(str((result.get("result") or {}).get("run_id")))
            except ValueError:
                continue
    return None


def _already_reported(history: Sequence[Any], run_id: uuid.UUID) -> bool:
    return any(
        item.get("kind") == REPORTED and item.get("run_id") == str(run_id)
        for message in history
        for item in (getattr(message, "attachments", None) or [])
    )


def reported_marker(followup: Followup) -> list[dict[str, Any]] | None:
    if followup.reported is None:
        return None
    return [{"kind": REPORTED, "run_id": str(followup.reported)}]


async def followup_note(session: AsyncSession, history: Sequence[Any]) -> Followup:
    """What the agent should say about the match search it started (L2).

    A finished result is told once: the reply that tells it is marked, and
    later turns see no note.
    """
    run_id = _latest_run_id(history)
    if run_id is None or _already_reported(history, run_id):
        return Followup()
    try:
        outcome = await ports.match_run_outcome(session, run_id)
    except Exception as exc:
        logger.warning("match run lookup failed", extra={"error": str(exc)[:300]})
        return Followup()
    if outcome is None:
        return Followup()
    if outcome.finished_at is None:
        return Followup(
            "The match search you started is still running. If they ask, say it is still"
            " running and that they will get a notification when it is done."
        )
    if outcome.failed:
        return Followup(
            "The match search you started did not finish. Say so once, in one sentence,"
            " and offer to try again.",
            reported=run_id,
        )
    return Followup(
        f"The match search you started has finished: {outcome.summary}. Say this once,"
        " in one sentence, before anything else, and that the kept ones are in Matches."
        " Do not list them.",
        reported=run_id,
    )


async def system_prompt(
    session: AsyncSession,
    profile_id: uuid.UUID | None,
    memory: ports.MemoryResult,
    followup: str = NO_FOLLOWUP,
) -> tuple[str, str]:
    prompt = prompts.load(PROMPT_MODULE, PROMPT_NAME)
    if profile_id is None:
        context = "No profile yet: they have not uploaded a resume. Interview them anyway."
    else:
        try:
            context = await ports.memory().context_for_prompt(session, profile_id)
        except Exception as exc:
            logger.warning("memory context failed", extra={"error": str(exc)[:300]})
            context = await ports.basic_context(session, profile_id)
    text = prompt.render(
        today=datetime.now(UTC).date().isoformat(),
        context=context,
        memory=memory_note(memory),
        followup=followup,
    )
    return text, prompt.version_tag


async def _turn(session: AsyncSession, turn: Turn) -> None:
    conversation = await session.get(Conversation, turn.conversation_id)
    if conversation is None:
        raise AppError("conversation vanished")
    profile_id = conversation.subject_id
    if profile_id is None:
        profile = await people_service.get_profile_for_user(session, turn.user.id)
        if profile is not None:
            profile_id = profile.id
            conversation.subject_kind, conversation.subject_id = "profile", profile.id

    history = await store.messages(session, turn.conversation_id, limit=store.HISTORY_MESSAGES)
    await store.add_message(
        session, turn.conversation_id, MessageRole.USER, turn.text, message_id=turn.user_message_id
    )
    if conversation.title is None:
        conversation.title = store.title_from(turn.text)
    conversation.updated_at = datetime.now(UTC)
    await session.commit()
    turn.emit(events.message_start(turn.conversation_id, turn.user_message_id, turn.message_id))

    memory = await _memory_pass(session, turn, profile_id, history)
    await session.commit()
    turn.emit(events.memory_update(memory))

    followup = await followup_note(session, history)
    prompt_text, version = await system_prompt(session, profile_id, memory, followup.note)
    factory = turn.toolbox_factory or DbToolBox
    toolbox: ToolBox = factory(
        session=session, user_id=turn.user.id, profile_id=profile_id, memory_result=memory
    )
    turn_input = loop.TurnInput(
        system_prompt=prompt_text,
        history=loop.history_items(history),
        user_text=turn.text,
        prompt_version=version,
    )

    spoken = ""  # text of the round being streamed, kept if the model fails mid-way
    total_in = total_out = 0
    try:
        async for event in loop.run_turn(turn_input, _Savepointed(toolbox, session)):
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
                        session,
                        turn.conversation_id,
                        MessageRole.ASSISTANT,
                        event.text,
                        tool_calls=[_call_json(c) for c in event.calls],
                        input_tokens=event.input_tokens,
                        output_tokens=event.output_tokens,
                    )
                    await store.add_message(
                        session,
                        turn.conversation_id,
                        MessageRole.TOOL,
                        "",
                        tool_results=[_result_json(r) for r in event.results],
                    )
                    await session.commit()
                    spoken = ""
            elif isinstance(event, loop.TurnDone):
                await store.add_message(
                    session,
                    turn.conversation_id,
                    MessageRole.ASSISTANT,
                    event.text,
                    message_id=turn.message_id,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    attachments=reported_marker(followup),
                )
                await session.commit()
                turn.emit(
                    events.message_end(turn.message_id, event.stop_reason, total_in, total_out)
                )
    except LlmError as exc:
        await session.rollback()
        logger.warning("agent model call failed", extra={"error": str(exc)[:300]})
        await store.add_message(
            session,
            turn.conversation_id,
            MessageRole.ASSISTANT,
            spoken,
            message_id=turn.message_id,
            input_tokens=total_in,
            output_tokens=total_out,
        )
        await session.commit()
        turn.emit(events.error(exc.code, "The model did not answer. Please try again."))
        turn.emit(events.message_end(turn.message_id, "error", total_in, total_out))


class _Savepointed:
    """Runs each tool in a savepoint, so a failed tool cannot break the turn's session."""

    def __init__(self, inner: ToolBox, session: AsyncSession) -> None:
        self._inner = inner
        self._session = session

    def specs(self) -> list[Any]:
        return self._inner.specs()

    async def run(self, name: str, arguments: dict[str, Any]) -> Any:
        savepoint = await self._session.begin_nested()
        try:
            outcome = await self._inner.run(name, arguments)
        except BaseException:
            await savepoint.rollback()
            raise
        if outcome.ok:
            await savepoint.commit()
        else:
            await savepoint.rollback()
        return outcome
