"""L2: after the agent starts a match search, the person is told when it is done, once."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import conversations as service
from app.agent.models import Message
from app.contracts import FunnelCounts
from app.delivery.models import Notification
from app.matching import service as matching_service
from app.matching import store as match_store
from app.matching import tasks as match_tasks
from app.matching.models import MatchRun
from tests.agent.conftest import FakeMemory, World
from tests.agent.helpers import ALICE, Plan, call, new_conversation, post, results_by_name


async def _messages(db: AsyncSession, cid: str) -> list[Message]:
    return list(
        (
            await db.scalars(
                select(Message)
                .where(Message.conversation_id == uuid.UUID(cid))
                .order_by(Message.created_at, Message.id)
            )
        ).all()
    )


async def _finish(db: AsyncSession, run_id: uuid.UUID, kept: int, ruled_out: int) -> None:
    run = await db.get(MatchRun, run_id)
    assert run is not None
    match_store.write_counts(run, FunnelCounts(kept=kept, ruled_out=ruled_out), "done")
    run.finished_at = datetime.now(UTC)
    await db.commit()  # the API's own session must see it


async def test_find_matches_asks_for_a_notification_and_the_next_reply_mentions_it_once(
    client: httpx.AsyncClient, db: AsyncSession, world: World, memory: FakeMemory
) -> None:
    Plan([call("find_matches")], ["Started. I'll let you know when it's done."]).install()
    cid = await new_conversation(client, ALICE)
    _, evs = await post(client, ALICE, cid, "Find me matches please")
    result = results_by_name(evs)["find_matches"]["result"]
    assert "notification" in result["when_done"]
    run_id = uuid.UUID(result["run_id"])
    queued = await db.scalar(
        text(
            "SELECT args->>'notify' FROM procrastinate_jobs"
            " WHERE task_name = 'matching.run_for_profile' AND args->>'run_id' = :rid"
        ),
        {"rid": str(run_id)},
    )
    assert queued == "true"

    history = await _messages(db, cid)
    still = await service.followup_note(db, history)
    assert "still running" in still.note and still.reported is None

    await _finish(db, run_id, kept=2, ruled_out=34)
    note = await service.followup_note(db, history)
    assert "2 kept, 34 set aside" in note.note and note.reported == run_id

    # The next turn's system prompt carries it ...
    plan = Plan(["Done: two kept."]).install()
    await post(client, ALICE, cid, "Hi again")
    assert "2 kept, 34 set aside" in str(plan.seen[0])
    # ... and once it has been said, later replies get no note.
    db.expire_all()
    assert (await service.followup_note(db, await _messages(db, cid))).note == service.NO_FOLLOWUP


async def test_no_find_matches_means_no_note(db: AsyncSession) -> None:
    assert (await service.followup_note(db, [])).note == service.NO_FOLLOWUP


async def test_a_finished_run_notifies_the_person_with_the_counts(
    db: AsyncSession, world: World
) -> None:
    run_id = await matching_service.start_profile_run(db, world.profile.id, notify=True)
    await _finish(db, run_id, kept=3, ruled_out=12)
    notification_id = await matching_service.notify_run_done(db, run_id)
    row = await db.get(Notification, notification_id)
    assert row is not None and row.user_id == world.alice.id
    assert row.kind == matching_service.NOTIFICATION_KIND
    assert row.payload["message"] == "Your match search is done: 3 kept, 12 set aside"
    assert row.payload["kept"] == 3 and row.payload["ruled_out"] == 12


async def test_an_unfinished_run_sends_nothing(db: AsyncSession, world: World) -> None:
    run_id = await matching_service.start_profile_run(db, world.profile.id)
    assert await matching_service.notify_run_done(db, run_id) is None
    assert (await db.scalars(select(Notification))).all() == []


async def test_the_task_only_notifies_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[uuid.UUID] = []

    async def fake_notify(run_id: uuid.UUID) -> None:
        seen.append(run_id)

    async def nothing(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(match_tasks, "_notify", fake_notify)
    monkeypatch.setattr(match_tasks.funnel, "run_profile", nothing)
    monkeypatch.setattr(match_tasks, "_restart", nothing)
    rid = uuid.uuid4()
    await match_tasks.run_for_profile_task.func(str(uuid.uuid4()), run_id=str(rid))
    assert seen == []
    await match_tasks.run_for_profile_task.func(str(uuid.uuid4()), run_id=str(rid), notify=True)
    assert seen == [rid]
