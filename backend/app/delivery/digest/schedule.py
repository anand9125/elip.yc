"""The scheduler: every 15 minutes, enqueue a digest for each person whose hour has come.

Each person has a ``digest_settings`` row with ``next_due_at`` (UTC). A tick
takes the rows that are due (indexed, ``FOR UPDATE SKIP LOCKED``, in batches),
enqueues one task per person for their local date, and moves ``next_due_at``
to the same hour on the next local day. ``last_enqueued_date`` and the queue's
``queueing_lock`` make sure one date is never enqueued twice, and the unique
``digests`` row makes the task itself idempotent.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery.digest.config import get_digest_config
from app.delivery.digest.models import DigestSettings
from app.delivery.digest.zones import default_zone, local_date, next_due
from app.delivery.models import Digest
from app.people import service as people_service

logger = logging.getLogger(__name__)

# (session, profile id, local date, delay in seconds) -> None. Enqueues the task.
Enqueue = Callable[[AsyncSession, uuid.UUID, date, int], Awaitable[None]]


@dataclass(frozen=True)
class Enqueued:
    profile_id: uuid.UUID
    digest_date: date
    delay_seconds: int


def spread_offset(profile_id: uuid.UUID, window: int) -> int:
    """A fixed offset in ``[0, window)`` for this person, so starts are spread out."""
    if window <= 0:
        return 0
    return int.from_bytes(hashlib.sha256(profile_id.bytes).digest()[:4], "big") % window


def new_settings(profile_id: uuid.UUID, country: str | None, now: datetime) -> DigestSettings:
    config = get_digest_config()
    zone = default_zone(country)
    return DigestSettings(
        profile_id=profile_id,
        enabled=True,
        hour=config.default_hour,
        timezone=zone,
        next_due_at=next_due(now, config.default_hour, zone, None),
    )


async def get_or_create_settings(
    session: AsyncSession, profile_id: uuid.UUID, country: str | None, now: datetime
) -> DigestSettings:
    row = await session.scalar(
        select(DigestSettings).where(DigestSettings.profile_id == profile_id)
    )
    if row is None:
        row = new_settings(profile_id, country, now)
        session.add(row)
        await session.flush()
    return row


async def backfill_settings(session: AsyncSession, now: datetime, limit: int = 5000) -> int:
    """Create settings rows for profiles that have none. Returns how many.

    Pages through profiles with ``people.service.page_profile_countries``.
    """
    created = 0
    after: uuid.UUID | None = None
    while created < limit:
        page = await people_service.page_profile_countries(session, after=after, limit=500)
        if not page:
            break
        after = page[-1][0]
        have = set(
            await session.scalars(
                select(DigestSettings.profile_id).where(
                    DigestSettings.profile_id.in_([pid for pid, _ in page])
                )
            )
        )
        for profile_id, country in page:
            if profile_id in have or created >= limit:
                continue
            session.add(new_settings(profile_id, country, now))
            created += 1
    await session.flush()
    return created


def reschedule(row: DigestSettings, now: datetime) -> None:
    """After the hour, zone or on/off changes: the next due time from now."""
    row.next_due_at = next_due(now, row.hour, row.timezone, row.last_enqueued_date)


async def tick(session: AsyncSession, now: datetime, enqueue: Enqueue) -> list[Enqueued]:
    """One scheduler pass at ``now``. Enqueues in the session's transaction."""
    config = get_digest_config()
    await backfill_settings(session, now)
    stale = timedelta(hours=config.stale_hours)
    done: list[Enqueued] = []
    while True:
        rows = (
            await session.scalars(
                select(DigestSettings)
                .where(DigestSettings.enabled.is_(True), DigestSettings.next_due_at <= now)
                .order_by(DigestSettings.next_due_at, DigestSettings.id)
                .limit(config.batch_size)
                .with_for_update(skip_locked=True)
            )
        ).all()
        if not rows:
            return done
        for row in rows:
            day = local_date(row.next_due_at, row.timezone)
            if row.last_enqueued_date != day and now - row.next_due_at <= stale:
                already = await session.scalar(
                    select(Digest.id).where(
                        Digest.profile_id == row.profile_id, Digest.digest_date == day
                    )
                )
                if already is None:
                    delay = spread_offset(row.profile_id, config.spread_seconds)
                    await enqueue(session, row.profile_id, day, delay)
                    done.append(Enqueued(row.profile_id, day, delay))
            elif row.last_enqueued_date != day:
                logger.warning(
                    "digest skipped: too late",
                    extra={"profile_id": str(row.profile_id), "date": day.isoformat()},
                )
            row.last_enqueued_date = max(day, row.last_enqueued_date or day)
            row.next_due_at = next_due(now, row.hour, row.timezone, row.last_enqueued_date)
        await session.flush()
