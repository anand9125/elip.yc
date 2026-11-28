"""The scheduler with a controlled clock: each person once, at their own hour, never twice."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery.digest import zones
from app.delivery.digest.models import DigestSettings
from app.delivery.digest.tasks import run_tick
from tests.delivery.digest.conftest import make_person

START = datetime(2026, 11, 28, 0, 0, tzinfo=UTC)


async def _queued(session: AsyncSession) -> list[tuple[str, str, str]]:
    rows = await session.execute(
        text(
            "SELECT args->>'profile_id', args->>'digest_date', queueing_lock "
            "FROM procrastinate_jobs WHERE task_name = 'delivery.send_digest' ORDER BY id"
        )
    )
    return [tuple(r) for r in rows.all()]  # type: ignore[misc]


def test_default_zone_from_country() -> None:
    assert zones.default_zone("IN") == "Asia/Kolkata"
    assert zones.default_zone("de") == "Europe/Berlin"
    assert zones.default_zone("US") == "UTC"  # several zones
    assert zones.default_zone(None) == "UTC"


def test_next_due_is_the_next_local_hour_not_already_enqueued() -> None:
    now = datetime(2026, 11, 28, 1, 0, tzinfo=UTC)  # 06:30 in Kolkata
    due = zones.next_due(now, 7, "Asia/Kolkata", None)
    assert due == datetime(2026, 11, 28, 1, 30, tzinfo=UTC)
    # Already enqueued today: tomorrow.
    assert zones.next_due(now, 7, "Asia/Kolkata", date(2026, 11, 28)) == due + timedelta(days=1)
    # The hour has passed today: tomorrow, not now.
    late = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    assert zones.next_due(late, 7, "Asia/Kolkata", None).date() == date(2026, 11, 29)


async def test_three_time_zones_each_enqueued_once_at_their_own_hour(db: AsyncSession) -> None:
    people = {}
    for email, country, zone in [
        ("in@x.test", "IN", "Asia/Kolkata"),
        ("gb@x.test", "GB", "Europe/London"),
        ("us@x.test", "US", "America/New_York"),
    ]:
        _, pid = await make_person(db, email, country)
        people[pid] = zone
    await db.commit()

    # The first tick creates settings rows: IN and GB from their country, US gets UTC.
    await run_tick(START)
    rows = {r.profile_id: r for r in (await db.scalars(select(DigestSettings))).all()}
    assert sorted(r.timezone for r in rows.values()) == ["Asia/Kolkata", "Europe/London", "UTC"]
    us = next(pid for pid, z in people.items() if z == "America/New_York")
    await db.execute(
        update(DigestSettings)
        .where(DigestSettings.profile_id == us)
        .values(
            timezone="America/New_York",
            next_due_at=zones.next_due(START, 7, "America/New_York", None),
        )
    )
    await db.commit()

    seen: dict[uuid.UUID, list[tuple[str, datetime]]] = defaultdict(list)
    before = 0
    now = START
    while now < START + timedelta(days=3):
        await run_tick(now)
        await run_tick(now)  # a second tick at the same moment adds nothing
        queued = await _queued(db)
        for pid, day, _lock in queued[before:]:
            seen[uuid.UUID(pid)].append((day, now))
        before = len(queued)
        now += timedelta(minutes=15)

    assert set(seen) == set(people)
    for pid, zone in people.items():
        days = [d for d, _ in seen[pid]]
        assert len(days) == len(set(days)), f"{zone}: a date enqueued twice: {days}"
        assert len(days) >= 2
        for day, at in seen[pid]:
            local = at.astimezone(ZoneInfo(zone))
            assert local.date().isoformat() == day
            assert local.hour == 7 and local.minute < 15, (zone, local)

    # The queue's own lock names the person and the date.
    locks = [lock for *_, lock in await _queued(db)]
    assert len(locks) == len(set(locks))


async def test_load_is_spread_inside_the_window(db: AsyncSession) -> None:
    from app.delivery.digest.schedule import spread_offset

    offsets = {spread_offset(uuid.uuid4(), 840) for _ in range(200)}
    assert all(0 <= o < 840 for o in offsets)
    assert len(offsets) > 100


async def test_disabled_and_already_sent_people_are_not_enqueued(db: AsyncSession) -> None:
    from app.delivery.models import Digest

    _, off = await make_person(db, "off@x.test", "IN")
    _, done = await make_person(db, "done@x.test", "IN")
    await db.commit()
    await run_tick(START)
    await db.execute(
        update(DigestSettings).where(DigestSettings.profile_id == off).values(enabled=False)
    )
    db.add(Digest(profile_id=done, digest_date=date(2026, 11, 28), status="empty", match_ids=[]))
    await db.commit()
    await run_tick(datetime(2026, 11, 28, 1, 35, tzinfo=UTC))  # 07:05 in Kolkata
    assert await _queued(db) == []


async def test_a_long_outage_skips_the_stale_digest(db: AsyncSession) -> None:
    _, pid = await make_person(db, "late@x.test", "IN")
    await db.commit()
    await run_tick(START)
    await run_tick(START + timedelta(days=1, hours=1))  # 25 h later: yesterday's is stale
    queued = await _queued(db)
    assert queued == []
    row = await db.scalar(select(DigestSettings).where(DigestSettings.profile_id == pid))
    assert row is not None and row.next_due_at > START + timedelta(days=1, hours=1)
