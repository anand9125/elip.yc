"""Applying memory through people.service, memory_events, idempotence, prompt context."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.memory import extract as ex
from app.agent.memory import service
from app.agent.memory.types import MemoryMessage
from app.agent.models import Conversation, MemoryEvent, Message
from app.contracts import ProfileData, SkillData
from app.core.auth_models import User
from app.llm import gateway
from app.people import service as people
from tests.agent.memory.helpers import raw_op, reply


async def setup(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    from app.people import profiles  # test setup only; the code under test uses service

    user = User(email=f"m-{uuid.uuid4().hex[:6]}@example.com", role="candidate")
    db.add(user)
    await db.flush()
    row = await profiles.get_or_create_for_user(db, user.id)
    await profiles.write_data(
        db,
        row,
        ProfileData(
            headline="Backend engineer, payments",
            current_title="Senior Engineer",
            current_company="Razorpay",
            years_experience=7,
            location="Bengaluru, India",
            country="IN",
            skills=[SkillData(name="Go"), SkillData(name="PostgreSQL")],
        ),
    )
    conv = Conversation(user_id=user.id, side="candidate")
    db.add(conv)
    await db.flush()
    return row.id, conv.id


async def message(db: AsyncSession, conversation_id: uuid.UUID, content: str) -> uuid.UUID:
    msg = Message(conversation_id=conversation_id, role="user", content=content)
    db.add(msg)
    await db.flush()
    return msg.id


async def learn(
    db: AsyncSession, profile_id: uuid.UUID, conv: uuid.UUID, text: str, *ops, clarify=None
):  # type: ignore[no-untyped-def]
    gateway.fake_llm.on_structured(ex.PURPOSE, reply(*ops, clarify=clarify))
    msg = await message(db, conv, text)
    update = await service.extract_and_apply(
        db,
        profile_id=profile_id,
        conversation_id=conv,
        message_id=msg,
        text=text,
        recent_messages=[MemoryMessage(role="assistant", content="What matters to you?")],
    )
    return msg, update


async def events(db: AsyncSession, message_id: uuid.UUID) -> list[MemoryEvent]:
    return list(await db.scalars(select(MemoryEvent).where(MemoryEvent.message_id == message_id)))


async def test_a_statement_is_stored_with_its_message_and_an_event(db: AsyncSession) -> None:
    profile, conv = await setup(db)
    text = "I will never work on-site. I'd like fintech."
    msg, update = await learn(
        db,
        profile,
        conv,
        text,
        raw_op(statement="I will never work on-site"),
        raw_op(
            statement="I'd like fintech",
            kind="preference",
            dimension="industry",
            operator="in",
            values=["fintech"],
        ),
    )
    assert [r.dimension.value for r in update.created] == ["work_mode", "industry"]
    assert update.closed == []
    assert update.clarify is None
    # One short line for the message, not one per rule (L2).
    assert update.learned == [
        'Noted dealbreaker "I will never work on-site"; preference "I\'d like fintech".'
    ]
    active = await people.list_active_preferences(db, profile)
    assert {r.id for r in active} == {r.id for r in update.created}
    assert all(r.source_message_id == msg for r in active)
    rows = await events(db, msg)
    assert [e.learned for e in rows] == [*update.learned, service.NOTHING_LEARNED]
    assert [e.created_preference_ids for e in rows] == [[r.id] for r in update.created]
    assert all(e.conversation_id == conv and e.closed_preference_ids == [] for e in rows)


async def test_a_change_of_mind_closes_and_links_the_old_row(db: AsyncSession) -> None:
    profile, conv = await setup(db)
    _, first = await learn(
        db,
        profile,
        conv,
        "I will never work on-site.",
        raw_op(statement="I will never work on-site"),
    )
    old = first.created[0]
    msg, update = await learn(
        db,
        profile,
        conv,
        "On-site is fine now, but I won't do hybrid.",
        raw_op("replace", target="p1", statement="I won't do hybrid", values=["hybrid"]),
    )
    (new,) = update.created
    (closed,) = update.closed
    assert closed.id == old.id
    assert closed.active is False
    assert closed.superseded_by == new.id
    assert update.learned == ['Updated: "I won\'t do hybrid" (was "I will never work on-site").']
    assert [r.id for r in await people.list_active_preferences(db, profile)] == [new.id]
    (event,) = await events(db, msg)
    assert (event.created_preference_ids, event.closed_preference_ids) == ([new.id], [old.id])


async def test_forget_that_closes_without_replacement(db: AsyncSession) -> None:
    profile, conv = await setup(db)
    _, first = await learn(
        db,
        profile,
        conv,
        "I will never work on-site.",
        raw_op(statement="I will never work on-site"),
    )
    msg, update = await learn(
        db, profile, conv, "Forget that.", raw_op("close", target="p1", statement="Forget that")
    )
    assert update.created == []
    assert [r.id for r in update.closed] == [first.created[0].id]
    assert update.closed[0].active is False
    assert update.learned == ['Dropped: "I will never work on-site".']
    assert await people.list_active_preferences(db, profile) == []
    (event,) = await events(db, msg)
    assert event.closed_preference_ids == [first.created[0].id]


async def test_the_same_message_twice_changes_nothing(db: AsyncSession) -> None:
    profile, conv = await setup(db)
    text = "I will never work on-site."
    msg, first = await learn(db, profile, conv, text, raw_op(statement=text))
    assert len(first.created) == 1
    calls = len(gateway.fake_llm.requests)
    again = await service.extract_and_apply(
        db, profile_id=profile, conversation_id=conv, message_id=msg, text=text, recent_messages=[]
    )
    assert again == service.MemoryUpdate()
    assert len(gateway.fake_llm.requests) == calls, "no second model call"
    assert len(await people.list_active_preferences(db, profile)) == 1
    assert len(await events(db, msg)) == 1


async def test_a_message_that_changes_nothing_is_still_idempotent(db: AsyncSession) -> None:
    profile, conv = await setup(db)
    msg, update = await learn(
        db, profile, conv, "I want something better.", clarify="Better in what way?"
    )
    assert update.created == update.closed == update.learned == []
    assert update.clarify == "Better in what way?"
    (marker,) = await events(db, msg)
    assert marker.learned == service.NOTHING_LEARNED
    # A different reply the second time must still store nothing.
    gateway.fake_llm.on_structured(ex.PURPOSE, reply(raw_op(statement="something better")))
    again = await service.extract_and_apply(
        db,
        profile_id=profile,
        conversation_id=conv,
        message_id=msg,
        text="I want something better.",
        recent_messages=[],
    )
    assert again.created == []
    assert await people.list_active_preferences(db, profile) == []


async def test_dropped_proposals_store_nothing(db: AsyncSession) -> None:
    profile, conv = await setup(db)
    text = "I'm pregnant so I can't work on-site."
    _, update = await learn(db, profile, conv, text, raw_op(statement=text))
    assert update.created == []
    assert await people.list_active_preferences(db, profile) == []


async def test_context_for_prompt(db: AsyncSession) -> None:
    profile, conv = await setup(db)
    empty = await service.context_for_prompt(db, profile)
    assert "Dealbreakers (hard rules):\n(none)" in empty
    text = "I will never work on-site. Ideally 40 LPA or more."
    await learn(
        db,
        profile,
        conv,
        text,
        raw_op(statement="I will never work on-site"),
        raw_op(
            statement="Ideally 40 LPA or more",
            kind="preference",
            dimension="salary",
            operator="gte",
            values=[],
            amount=4000000,
            currency="INR",
            weight=0.6,
        ),
    )
    context = await service.context_for_prompt(db, profile)
    assert context == "\n".join(
        [
            "Profile:",
            "Headline: Backend engineer, payments",
            "Current role: Senior Engineer at Razorpay",
            "Experience: 7 years",
            "Location: Bengaluru, India",
            "Country: IN",
            "Skills: Go, PostgreSQL",
            "",
            "Dealbreakers (hard rules):",
            '- work_mode not_in onsite (they said: "I will never work on-site")',
            "",
            "Preferences (leanings):",
            '- salary gte 4000000 INR a year, weight 0.6 (they said: "Ideally 40 LPA or more")',
        ]
    )


def test_note_line_is_one_short_line() -> None:
    from app.agent.memory.extract import Operation
    from app.contracts import PreferenceData

    def pref(dim: str, op: str, value: object, statement: str) -> PreferenceData:
        return PreferenceData.model_validate(
            {
                "kind": "preference",
                "dimension": dim,
                "operator": op,
                "value": value,
                "weight": 0.5,
                "statement": statement,
            }
        )

    ops = [
        Operation(
            "add",
            "s",
            data=pref("other", "matches", "level: lead or principal", "lead or principal"),
        ),
        Operation("add", "s", data=pref("role_type", "in", ["design"], "product designer")),
        Operation("add", "s", data=pref("industry", "in", ["healthcare"], "healthtech")),
    ]
    line = service.note_line(ops)
    assert line == 'Noted preferences "lead or principal", "product designer", "healthtech".'
    assert "\n" not in line
    assert service.note_line(ops[:1]) == 'Noted a preference: "lead or principal".'
