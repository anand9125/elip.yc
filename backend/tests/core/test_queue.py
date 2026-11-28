"""The queue: a job is enqueued in the caller's transaction, and a failing job is retried."""

from __future__ import annotations

import pytest
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit_models import AuditLog
from app.core.auth_models import User
from app.core.db import get_sessionmaker
from app.core.queue import TASK_MODULES, enqueue, queue_app
from app.core.tasks import PING_ACTION, ping
from app.core.worker import run_worker


async def _jobs(session: AsyncSession) -> list[tuple[str, str, int]]:
    rows = await session.execute(
        text("SELECT task_name, status::text, attempts FROM procrastinate_jobs ORDER BY id")
    )
    return [(row[0], row[1], row[2]) for row in rows]


async def _drain() -> None:
    """Run the worker until nothing is waiting (a retried job waits a moment)."""
    for _ in range(10):
        await run_worker(wait=False)
        async with get_sessionmaker()() as session:
            waiting = await session.scalar(
                text("SELECT count(*) FROM procrastinate_jobs WHERE status IN ('todo', 'doing')")
            )
        if not waiting:
            return
    raise AssertionError("the queue did not drain")


async def test_rolled_back_transaction_enqueues_nothing(db: AsyncSession) -> None:
    async with get_sessionmaker()() as session:
        session.add(User(email="rollback@example.test"))
        job_id = await enqueue(session, ping, key="rolled-back")
        assert job_id > 0
        # Inside the transaction the job is there...
        assert len(await _jobs(session)) == 1
        await session.rollback()

    # ...and after the rollback neither the row nor the job exists.
    assert await _jobs(db) == []
    assert await db.scalar(select(func.count()).select_from(User)) == 0


async def test_committed_transaction_enqueues_with_the_data(db: AsyncSession) -> None:
    async with get_sessionmaker()() as session:
        session.add(User(email="commit@example.test"))
        await enqueue(session, ping, key="committed")
        # Another connection cannot see the job before the commit.
        assert await _jobs(db) == []
        await db.rollback()
        await session.commit()

    assert await _jobs(db) == [("core.ping", "todo", 0)]
    assert await db.scalar(select(func.count()).select_from(User)) == 1


async def test_worker_runs_the_job(db: AsyncSession) -> None:
    async with get_sessionmaker()() as session:
        await enqueue(session, ping, key="run-once")
        await session.commit()

    await _drain()

    rows = (await db.scalars(select(AuditLog).where(AuditLog.action == PING_ACTION))).all()
    assert [(row.entity_key, row.after) for row in rows] == [("run-once", {"attempts": 1})]
    assert await _jobs(db) == []  # successful jobs are deleted


async def test_failing_job_is_retried(db: AsyncSession) -> None:
    async with get_sessionmaker()() as session:
        await enqueue(session, ping, key="flaky", fail_first=1)
        await session.commit()

    await _drain()

    row = await db.scalar(select(AuditLog).where(AuditLog.entity_key == "flaky"))
    assert row is not None
    assert row.after == {"attempts": 2}  # failed once, succeeded on the retry


async def test_job_that_keeps_failing_ends_failed(db: AsyncSession) -> None:
    async with get_sessionmaker()() as session:
        await enqueue(session, ping, key="doomed", fail_first=99)
        await session.commit()

    await _drain()

    # max_attempts=3 allows three retries: four runs, then the job stays as failed.
    assert await _jobs(db) == [("core.ping", "failed", 4)]
    assert await db.scalar(select(func.count()).select_from(AuditLog)) == 0


async def test_task_is_idempotent(db: AsyncSession) -> None:
    for _ in range(2):
        async with get_sessionmaker()() as session:
            await enqueue(session, ping, key="same-key")
            await session.commit()
        await _drain()
    assert await db.scalar(select(func.count()).select_from(AuditLog)) == 1


async def test_queueing_lock_prevents_duplicates(db: AsyncSession) -> None:
    async with get_sessionmaker()() as session:
        await enqueue(session, ping, key="a", queueing_lock="match:profile-1")
        await session.commit()
    async with get_sessionmaker()() as session:
        with pytest.raises(AlreadyEnqueued):
            await enqueue(session, ping, key="b", queueing_lock="match:profile-1")
        await session.rollback()
    assert len(await _jobs(db)) == 1


def test_every_module_has_a_tasks_file_the_worker_imports() -> None:
    import importlib

    for path in TASK_MODULES:
        importlib.import_module(path)
    assert "core.ping" in queue_app.tasks
