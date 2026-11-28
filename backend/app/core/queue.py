"""The job queue: Procrastinate on the same Postgres as the data (decision B6).

Because the queue lives in the database, a job can be enqueued in the same
transaction as the rows it works on: :func:`enqueue` uses the caller's
session, so the job exists if and only if that transaction commits.

Each module declares its tasks in its own ``tasks.py``::

    from app.core.queue import DEFAULT_RETRY, queue_app

    @queue_app.task(name="jobs.refresh_source", retry=DEFAULT_RETRY)
    async def refresh_source(source_id: str) -> None: ...

Task arguments must be JSON values (pass ids as strings). Every task must be
idempotent: it can run more than once.
"""

from __future__ import annotations

from typing import Any

import psycopg
from procrastinate import App, PsycopgConnector, RetryStrategy
from procrastinate.tasks import Task
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings

# Every module's tasks file. The worker imports these so all tasks are registered.
TASK_MODULES = [
    "app.core.tasks",
    "app.people.tasks",
    "app.jobs.tasks",
    "app.matching.tasks",
    "app.agent.tasks",
    "app.delivery.tasks",
    "app.companies.tasks",
    "app.evals.tasks",
]

# Up to five retries after the first run, waiting 5 s, 25 s, 125 s, 625 s and
# 3,125 s. (Procrastinate's `max_attempts` counts retries, not runs.)
DEFAULT_RETRY = RetryStrategy(max_attempts=5, exponential_wait=5)


def _make_app() -> App:
    settings = get_settings()
    connector = PsycopgConnector(conninfo=settings.psycopg_dsn, min_size=1, max_size=4)
    return App(connector=connector, import_paths=TASK_MODULES)


queue_app: App = _make_app()


async def raw_connection(session: AsyncSession) -> psycopg.AsyncConnection[Any]:
    """The psycopg connection under a session, inside the session's transaction."""
    connection = await session.connection()
    raw = await connection.get_raw_connection()
    driver = raw.driver_connection
    if not isinstance(driver, psycopg.AsyncConnection):
        raise TypeError(f"expected a psycopg AsyncConnection, got {type(driver).__name__}")
    return driver


async def enqueue(
    session: AsyncSession,
    task: Task[Any, Any, Any],
    *,
    queueing_lock: str | None = None,
    lock: str | None = None,
    schedule_in_seconds: int | None = None,
    priority: int | None = None,
    **task_kwargs: Any,
) -> int:
    """Enqueue ``task`` inside the session's transaction. Returns the job id.

    The job becomes visible to workers only when the session commits; a
    rollback removes it. ``queueing_lock`` makes the job unique while it waits
    (a second enqueue raises ``procrastinate.exceptions.AlreadyEnqueued``);
    ``lock`` stops two jobs with the same lock running at the same time.
    """
    connection = await raw_connection(session)
    options: dict[str, Any] = {"connection": connection}
    if queueing_lock is not None:
        options["queueing_lock"] = queueing_lock
    if lock is not None:
        options["lock"] = lock
    if schedule_in_seconds is not None:
        options["schedule_in"] = {"seconds": schedule_in_seconds}
    if priority is not None:
        options["priority"] = priority
    return await task.configure(**options).defer_async(**task_kwargs)
