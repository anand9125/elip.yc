"""Queue tasks: the 15-minute scheduler tick and the per-person digest."""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, date, datetime

from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import session_scope
from app.core.queue import DEFAULT_RETRY, enqueue, queue_app
from app.delivery.digest import runner, schedule
from app.delivery.digest.config import get_digest_config

_config = get_digest_config()


@queue_app.task(name="delivery.send_digest", queue="default", retry=DEFAULT_RETRY)
async def send_digest(profile_id: str, digest_date: str) -> str | None:
    """One person's digest for one local date. Idempotent; a failed email is retried."""
    outcome = await runner.run_digest(uuid.UUID(profile_id), date.fromisoformat(digest_date))
    return outcome.status.value if outcome.status else None


async def enqueue_digest(
    session: AsyncSession, profile_id: uuid.UUID, day: date, delay: int
) -> None:
    with contextlib.suppress(AlreadyEnqueued):
        await enqueue(
            session,
            send_digest,
            queueing_lock=f"digest:{profile_id}:{day.isoformat()}",
            lock=f"digest:{profile_id}",
            schedule_in_seconds=delay or None,
            profile_id=str(profile_id),
            digest_date=day.isoformat(),
        )


async def run_tick(now: datetime | None = None) -> int:
    async with session_scope() as session:
        done = await schedule.tick(session, now or datetime.now(UTC), enqueue_digest)
    return len(done)


@queue_app.periodic(cron=_config.tick_cron, periodic_id="delivery.digest_tick")
@queue_app.task(name="delivery.digest_tick", queue="default", queueing_lock="delivery.digest_tick")
async def digest_tick(timestamp: int) -> int:
    """Enqueue the digests that are due. Returns how many."""
    return await run_tick(datetime.fromtimestamp(timestamp, UTC))
