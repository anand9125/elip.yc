"""The whole path on the fixtures: the match engine (fake judge), the digest, the queue task."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import MatchTrigger
from app.core.email import ConsoleEmailSender
from app.delivery.digest import __main__ as ops
from app.delivery.digest.runner import run_digest
from app.delivery.models import Digest
from app.matching.models import MatchRun
from app.matching.sources import use_sources
from tests.matching.conftest import fake_judge, profile_id_for
from tests.matching.fixture_sources import FixtureSources

DAY = date(2026, 11, 28)


@pytest.fixture
def fixture_sources() -> Iterator[None]:
    with use_sources(FixtureSources()):
        yield


@pytest.fixture
def keep_all() -> None:
    from app import llm
    from app.matching.judge import PURPOSE

    llm.fake_llm.on_structured(PURPOSE, fake_judge)


@pytest.mark.usefixtures("fixture_sources", "keep_all")
async def test_digest_runs_daily_matching_then_sends_the_best_three(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender
) -> None:
    db = jobs_seeded
    pid = await profile_id_for(db, "asha.rao@example.com")
    out = await run_digest(pid, DAY, sender=console)
    assert out.status is not None and out.status.value == "sent"
    assert len(out.match_ids) == 3
    run = await db.scalar(select(MatchRun).where(MatchRun.subject_id == pid))
    assert run is not None and run.trigger == MatchTrigger.DAILY.value
    (message,) = console.sent
    assert message.subject == "3 new matches for you today"
    assert message.text.count("   See it: ") == 3


async def test_ops_counts_and_run(
    jobs_seeded: AsyncSession,
    console: ConsoleEmailSender,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.delivery.digest import runner
    from tests.delivery.digest.conftest import add_kept, make_person, open_job_ids

    db = jobs_seeded
    _, a = await make_person(db, "ops-a@x.test", "IN")
    await make_person(db, "ops-b@x.test", "IN")
    await add_kept(db, a, await open_job_ids(db, 2))
    await db.commit()
    monkeypatch.setattr(runner, "get_email_sender", lambda: console)

    await ops.run("ops-a@x.test", DAY, matching=False)
    await ops.run("ops-b@x.test", DAY, matching=False)
    assert json.loads(capsys.readouterr().out.splitlines()[0])["status"] == "sent"
    await ops.counts(DAY)
    assert json.loads(capsys.readouterr().out) == {
        "date": "2026-11-28", "sent": 1, "empty": 1, "failed": 0, "total": 2,
    }  # fmt: skip
    assert len((await db.scalars(select(Digest))).all()) == 2


async def test_the_queue_task_is_registered_with_a_retry() -> None:
    from app.core.queue import queue_app

    task = queue_app.tasks["delivery.send_digest"]
    assert task.retry_strategy is not None
    assert "delivery.digest_tick" in queue_app.tasks
    assert any(
        p.task.name == "delivery.digest_tick"
        for p in queue_app.periodic_registry.periodic_tasks.values()
    )


async def test_tick_enqueues_the_real_task(db: AsyncSession) -> None:
    from datetime import UTC, datetime

    from app.delivery.digest.tasks import run_tick
    from tests.delivery.digest.conftest import make_person

    _, pid = await make_person(db, "q@x.test", "IN")
    await db.commit()
    await run_tick(datetime(2026, 11, 28, 0, 0, tzinfo=UTC))
    assert await run_tick(datetime(2026, 11, 28, 1, 31, tzinfo=UTC)) == 1
    row = (
        await db.execute(
            text(
                "SELECT args, lock, scheduled_at FROM procrastinate_jobs WHERE task_name='delivery.send_digest'"
            )
        )
    ).one()
    assert row.args == {"profile_id": str(pid), "digest_date": "2026-11-28"}
    assert row.lock == f"digest:{pid}"
