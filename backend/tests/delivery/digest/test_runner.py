"""Choosing and sending one digest: no repeats, no dismissed or closed jobs, empty, failure."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email import ConsoleEmailSender, EmailSendError
from app.delivery.digest.runner import run_digest
from app.delivery.models import Digest, Notification
from app.jobs.models import Job
from app.matching.models import MatchFeedback
from tests.delivery.digest.conftest import FailingSender, add_kept, make_person, open_job_ids

DAY1 = date(2026, 11, 28)
DAY2 = date(2026, 11, 29)


async def _notifications(db: AsyncSession, user_id: uuid.UUID) -> list[Notification]:
    db.expire_all()
    return list(
        (await db.scalars(select(Notification).where(Notification.user_id == user_id))).all()
    )


async def test_second_digest_never_repeats_and_skips_dismissed_and_closed(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender
) -> None:
    db = jobs_seeded
    user_id, pid = await make_person(db, "repeat@x.test", "IN")
    jobs = await open_job_ids(db, 8)
    matches = await add_kept(db, pid, jobs)
    # The best one is dismissed, the second best one's job closes.
    db.add(MatchFeedback(match_id=matches[0], actor_id=user_id, action="dismissed"))
    await db.execute(update(Job).where(Job.id == jobs[1]).values(closed_at=datetime.now(UTC)))
    await db.commit()

    first = await run_digest(pid, DAY1, sender=console, run_matching=False)
    assert first.status is not None and first.status.value == "sent"
    assert first.match_ids == matches[2:5]

    second = await run_digest(pid, DAY2, sender=console, run_matching=False)
    assert second.match_ids == matches[5:8]
    assert not set(first.match_ids) & set(second.match_ids)

    third = await run_digest(pid, date(2026, 11, 30), sender=console, run_matching=False)
    assert third.status is not None and third.status.value == "empty"

    sent_jobs = {m.tags["digest_id"] for m in console.sent}
    assert len(console.sent) == 2 and len(sent_jobs) == 2
    for message in console.sent:
        assert str(matches[0]) not in message.text and str(matches[1]) not in message.text


async def test_running_again_for_the_same_date_does_nothing(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender
) -> None:
    db = jobs_seeded
    user_id, pid = await make_person(db, "again@x.test", "IN")
    await add_kept(db, pid, await open_job_ids(db, 2))
    await db.commit()
    a = await run_digest(pid, DAY1, sender=console, run_matching=False)
    b = await run_digest(pid, DAY1, sender=console, run_matching=False)
    assert a.digest_id == b.digest_id and len(console.sent) == 1
    assert len(await _notifications(db, user_id)) == 1


async def test_empty_digest_sends_no_email_writes_empty_and_one_notification(
    db: AsyncSession, console: ConsoleEmailSender
) -> None:
    user_id, pid = await make_person(db, "quiet@x.test", "GB")
    await db.commit()
    out = await run_digest(pid, DAY1, sender=console, run_matching=False)
    await run_digest(pid, DAY1, sender=console, run_matching=False)
    assert out.status is not None and out.status.value == "empty"
    assert console.sent == []
    row = await db.scalar(select(Digest).where(Digest.profile_id == pid))
    assert row is not None and row.status == "empty" and row.match_ids == []
    notes = await _notifications(db, user_id)
    assert len(notes) == 1
    assert notes[0].kind == "digest" and notes[0].payload["message"] == "No matches today"


async def test_failed_email_leaves_failed_and_a_retry_sends_once(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender
) -> None:
    db = jobs_seeded
    user_id, pid = await make_person(db, "fail@x.test", "IN")
    matches = await add_kept(db, pid, await open_job_ids(db, 3))
    await db.commit()

    failing = FailingSender()
    with pytest.raises(EmailSendError):
        await run_digest(pid, DAY1, sender=failing, run_matching=False)
    db.expire_all()
    row = await db.scalar(select(Digest).where(Digest.profile_id == pid))
    assert row is not None and row.status == "failed" and "provider down" in (row.error or "")
    assert row.match_ids == matches

    retry = await run_digest(pid, DAY1, sender=console, run_matching=False)
    again = await run_digest(pid, DAY1, sender=console, run_matching=False)
    assert retry.status is not None and retry.status.value == "sent"
    assert again.status is not None and again.status.value == "sent"
    assert len(console.sent) == 1 and failing.attempts == 1
    db.expire_all()
    row = await db.scalar(select(Digest).where(Digest.profile_id == pid))
    assert row is not None and row.status == "sent" and row.error is None and row.sent_at
    assert len(await _notifications(db, user_id)) == 1


async def test_max_matches_is_settable(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.delivery.digest import config

    monkeypatch.setenv("DIGEST_MAX_MATCHES", "5")
    config.get_digest_config.cache_clear()
    try:
        db = jobs_seeded
        _, pid = await make_person(db, "five@x.test", "IN")
        await add_kept(db, pid, await open_job_ids(db, 7))
        await db.commit()
        out = await run_digest(pid, DAY1, sender=console, run_matching=False)
        assert len(out.match_ids) == 5
    finally:
        config.get_digest_config.cache_clear()


async def test_email_has_reason_check_link_and_unsubscribe_headers(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender
) -> None:
    db = jobs_seeded
    _, pid = await make_person(db, "mail@x.test", "IN")
    matches = await add_kept(db, pid, await open_job_ids(db, 1))
    await db.commit()
    await run_digest(pid, DAY1, sender=console, run_matching=False)
    (message,) = console.sent
    assert message.to == "mail@x.test"
    assert message.subject == "1 new match for you today"
    assert "Why: Reason 0" in message.text and "[profile" not in message.text
    assert "Check: Check 0" in message.text
    assert f"/matches/{matches[0]}" in message.text
    assert message.html is not None and "Stop these emails" in message.html
    unsubscribe = message.headers["List-Unsubscribe"]
    assert unsubscribe.startswith("<") and "/api/delivery/digest/unsubscribe?token=" in unsubscribe
    assert message.headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


async def test_disabled_digest_writes_nothing(
    db: AsyncSession, console: ConsoleEmailSender
) -> None:
    from app.delivery.digest.models import DigestSettings
    from app.delivery.digest.schedule import new_settings

    _, pid = await make_person(db, "off@x.test", "IN")
    row: DigestSettings = new_settings(pid, "IN", datetime.now(UTC))
    row.enabled = False
    db.add(row)
    await db.commit()
    out = await run_digest(pid, DAY1, sender=console, run_matching=False)
    assert out.status is None
    assert await db.scalar(select(func.count()).select_from(Digest)) == 0


async def test_digest_goes_to_the_sign_in_address_not_the_resume_one(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender
) -> None:
    """L6: the resume's email may be old or not theirs; the sign-in address is proven."""
    from app.people.models import Profile

    db = jobs_seeded
    _, pid = await make_person(db, "signin@x.test", "IN")
    await db.execute(
        update(Profile).where(Profile.id == pid).values(contact_email="old@resume.test")
    )
    await add_kept(db, pid, await open_job_ids(db, 1))
    await db.commit()
    await run_digest(pid, DAY1, sender=console, run_matching=False)
    (message,) = console.sent
    assert message.to == "signin@x.test"


async def test_a_rule_check_is_not_prefixed_twice(
    jobs_seeded: AsyncSession, console: ConsoleEmailSender
) -> None:
    """L6: rule checks already read "Check: ..."; the email said "Check: Check: ..."."""
    from app.matching.models import Match

    db = jobs_seeded
    _, pid = await make_person(db, "twice@x.test", "IN")
    (mid,) = await add_kept(db, pid, await open_job_ids(db, 1))
    await db.execute(
        update(Match)
        .where(Match.id == mid)
        .values(to_check=['Check: salary not stated; you said: "at least 18 lakh"'])
    )
    await db.commit()
    await run_digest(pid, DAY1, sender=console, run_matching=False)
    (message,) = console.sent
    assert "Check: Check:" not in message.text
    assert "Check: salary not stated" in message.text
