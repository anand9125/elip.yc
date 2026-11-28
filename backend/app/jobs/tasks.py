"""Background tasks for the `jobs` module.

* ``jobs.scheduled_refresh`` runs on a cron (``JOBS_REFRESH_CRON``, every six
  hours by default) and enqueues one ``jobs.refresh_source`` per board.
* ``jobs.refresh_source`` refreshes one board; it writes an ``ingest_runs`` row.
* ``jobs.embed_backfill`` embeds open jobs that have no current vector.

Every task is idempotent: running one twice does the work once.
"""

from __future__ import annotations

from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy import select

from app.contracts import JobSourceStatus
from app.core.db import session_scope
from app.core.queue import DEFAULT_RETRY, enqueue, queue_app
from app.jobs import boards, embedding, ingest
from app.jobs.models import JobSource
from app.jobs.settings import get_jobs_settings

settings = get_jobs_settings()


@queue_app.periodic(cron=settings.refresh_cron, periodic_id="jobs.refresh")
@queue_app.task(name="jobs.scheduled_refresh", queue="jobs", queueing_lock="jobs.scheduled_refresh")
async def scheduled_refresh(timestamp: int) -> int:
    """Enqueue a refresh of every board that is not paused. Returns how many."""
    return await enqueue_all_refreshes()


async def enqueue_all_refreshes() -> int:
    queued = 0
    async with session_scope() as session:
        await boards.sync_boards(session)
        ids = (
            await session.scalars(
                select(JobSource.id).where(
                    JobSource.status != JobSourceStatus.PAUSED.value, JobSource.kind != "hosted"
                )
            )
        ).all()
        for source_id in ids:
            try:
                async with session.begin_nested():  # a duplicate must not abort the rest
                    await enqueue(
                        session,
                        refresh_source,
                        queueing_lock=f"jobs.refresh:{source_id}",
                        lock=f"jobs.refresh:{source_id}",
                        source_id=str(source_id),
                    )
            except AlreadyEnqueued:
                continue
            queued += 1
    return queued


@queue_app.task(name="jobs.refresh_source", queue="jobs", retry=DEFAULT_RETRY)
async def refresh_source(source_id: str) -> dict[str, object]:
    """Refresh one board. A board failure is recorded on the source, not raised."""
    options = ingest.RefreshOptions(embed=get_jobs_settings().embed_on_ingest)
    result = await ingest.refresh_source(source_id, options=options)
    return result.as_dict()


@queue_app.task(name="jobs.embed_backfill", queue="jobs", lock="jobs.embed_backfill")
async def embed_backfill(limit: int | None = None) -> dict[str, object]:
    """Embed open jobs without a vector for the current model (resumable)."""
    async with session_scope() as session:
        result = await embedding.backfill(session, limit=limit)
    return {"embedded": result.embedded, "remaining": result.remaining, "stopped": result.stopped}
