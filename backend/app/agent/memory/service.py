"""The public interface of memory: learn from a message, and describe what is known.

Both functions take the caller's session and never commit. Preference rows
are written only through ``app.people.service``; every change also writes a
``memory_events`` row that links the message to the rows it created and
closed.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.memory.extract import Extraction, Operation, extract
from app.agent.memory.types import MemoryMessage, MemoryUpdate
from app.agent.models import MemoryEvent
from app.contracts import PreferenceKind, PreferenceRecord, ProfileRecord
from app.people import service as people

# A memory_events row with this text and no ids marks a message as read when
# it changed nothing, so applying the same message again is still a no-op.
NOTHING_LEARNED = ""


def learned_sentence(op: Operation) -> str:
    if op.action == "close":
        assert op.target is not None
        return f'Dropped: "{op.target.statement}".'
    assert op.data is not None
    if op.action == "replace":
        assert op.target is not None
        return f'Updated: "{op.data.statement}" (was "{op.target.statement}").'
    label = "dealbreaker" if op.data.kind is PreferenceKind.DEALBREAKER else "preference"
    return f'Noted a {label}: "{op.data.statement}".'


_NOTE_QUOTE_CHARS = 60


def _quoted(text: str) -> str:
    text = text.strip().rstrip(".")
    if len(text) > _NOTE_QUOTE_CHARS:
        text = text[: _NOTE_QUOTE_CHARS - 1].rstrip() + "…"
    return f'"{text}"'


def note_line(ops: list[Operation]) -> str:
    """One short line for everything one message changed (L2: not one line per rule)."""
    if not ops:
        return NOTHING_LEARNED
    if len(ops) == 1:
        return learned_sentence(ops[0])
    parts: list[str] = []
    for kind, word in (
        (PreferenceKind.DEALBREAKER, "dealbreaker"),
        (PreferenceKind.PREFERENCE, "preference"),
    ):
        said = [
            _quoted(o.data.statement)
            for o in ops
            if o.action == "add" and o.data is not None and o.data.kind is kind
        ]
        if said:
            parts.append(f"{word}{'s' if len(said) > 1 else ''} {', '.join(dict.fromkeys(said))}")
    updated = [_quoted(o.data.statement) for o in ops if o.action == "replace" and o.data]
    if updated:
        parts.append(f"updated {', '.join(dict.fromkeys(updated))}")
    dropped = [_quoted(o.target.statement) for o in ops if o.action == "close" and o.target]
    if dropped:
        parts.append(f"dropped {', '.join(dict.fromkeys(dropped))}")
    return "Noted " + "; ".join(parts) + "."


async def _already_applied(session: AsyncSession, message_id: uuid.UUID) -> bool:
    # Serialise concurrent calls for the same message inside this transaction.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"memory:{message_id}"},
    )
    count = await session.scalar(
        select(func.count()).select_from(MemoryEvent).where(MemoryEvent.message_id == message_id)
    )
    return bool(count)


async def apply(
    session: AsyncSession,
    *,
    profile_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    extraction: Extraction,
) -> MemoryUpdate:
    """Write an extraction through ``people.service`` and record it in ``memory_events``."""
    update = MemoryUpdate(clarify=extraction.clarify)
    line = note_line(extraction.operations)
    for index, op in enumerate(extraction.operations):
        created: list[PreferenceRecord] = []
        closed: list[PreferenceRecord] = []
        if op.action == "add":
            assert op.data is not None
            created.append(
                await people.create_preference(
                    session, profile_id, op.data, source_message_id=message_id
                )
            )
        elif op.action == "replace":
            assert op.data is not None
            assert op.target is not None
            created.append(
                await people.replace_preference(
                    session, profile_id, op.target.id, op.data, source_message_id=message_id
                )
            )
            closed.append(
                op.target.model_copy(
                    update={
                        "active": False,
                        "superseded_by": created[-1].id,
                        "closed_at": created[-1].created_at,
                    }
                )
            )
        else:
            assert op.target is not None
            closed.append(await people.close_preference(session, profile_id, op.target.id))
        # The whole note goes on the first event, so a reload shows the same one line.
        sentence = line if index == 0 else NOTHING_LEARNED
        session.add(
            MemoryEvent(
                conversation_id=conversation_id,
                message_id=message_id,
                learned=sentence,
                created_preference_ids=[r.id for r in created],
                closed_preference_ids=[r.id for r in closed],
            )
        )
        update.created.extend(created)
        update.closed.extend(closed)
        if sentence:
            update.learned.append(sentence)
    if not extraction.operations:
        session.add(
            MemoryEvent(
                conversation_id=conversation_id,
                message_id=message_id,
                learned=NOTHING_LEARNED,
                created_preference_ids=[],
                closed_preference_ids=[],
            )
        )
    await session.flush()
    return update


async def extract_and_apply(
    session: AsyncSession,
    *,
    profile_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    text: str,
    recent_messages: list[MemoryMessage],
) -> MemoryUpdate:
    """Learn what the person's message ``text`` says about what they want or refuse.

    Stores dealbreakers and preferences (adds, replacements, drops) in the
    caller's transaction and returns what changed. A vague statement stores
    nothing and returns a ``clarify`` question. Applying the same
    ``message_id`` again changes nothing and returns an empty update.
    """
    if await _already_applied(session, message_id):
        return MemoryUpdate()
    active = await people.list_active_preferences(session, profile_id)
    extraction = await extract(text, recent_messages, active)
    return await apply(
        session,
        profile_id=profile_id,
        conversation_id=conversation_id,
        message_id=message_id,
        extraction=extraction,
    )


def _profile_lines(profile: ProfileRecord) -> list[str]:
    lines: list[str] = []
    role = " at ".join(x for x in (profile.current_title, profile.current_company) if x)
    facts = [
        ("Headline", profile.headline),
        ("Current role", role or None),
        ("Seniority", profile.seniority.value if profile.seniority else None),
        (
            "Experience",
            f"{profile.years_experience:g} years" if profile.years_experience is not None else None,
        ),
        ("Location", profile.location),
        ("Country", profile.country),
        ("Work authorisation", profile.work_authorization),
    ]
    lines += [f"{label}: {value}" for label, value in facts if value]
    if profile.skills:
        lines.append("Skills: " + ", ".join(s.name for s in profile.skills[:15]))
    return lines


def _rule(record: PreferenceRecord) -> str:
    value = record.model_dump(mode="json")["value"]
    if isinstance(value, list):
        shown = ", ".join(str(v) for v in value)
    elif isinstance(value, dict) and "amount" in value:
        shown = f"{value['amount']} {value['currency']} a year"
    elif isinstance(value, dict):
        shown = ", ".join([*value.get("countries", []), *value.get("cities", [])])
    else:
        shown = str(value)
    weight = "" if record.kind is PreferenceKind.DEALBREAKER else f", weight {record.weight:g}"
    return (
        f"- {record.dimension.value} {record.operator.value} {shown}{weight} "
        f'(they said: "{record.statement}")'
    )


async def context_for_prompt(session: AsyncSession, profile_id: uuid.UUID) -> str:
    """A compact text of the profile and the active dealbreakers and preferences."""
    profile = await people.get_profile(session, profile_id)
    active = await people.list_active_preferences(session, profile_id)
    dealbreakers = [r for r in active if r.kind is PreferenceKind.DEALBREAKER]
    preferences = [r for r in active if r.kind is PreferenceKind.PREFERENCE]
    parts = ["Profile:", *(_profile_lines(profile) or ["(empty)"])]
    parts += ["", "Dealbreakers (hard rules):", *([_rule(r) for r in dealbreakers] or ["(none)"])]
    parts += ["", "Preferences (leanings):", *([_rule(r) for r in preferences] or ["(none)"])]
    return "\n".join(parts)
