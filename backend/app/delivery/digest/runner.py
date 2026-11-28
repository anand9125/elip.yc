"""One person's digest for one local date: match, choose, record, notify, email.

Idempotent and safe to retry:

* A ``sent`` or ``empty`` digest for the date is final; running again does nothing.
* A ``failed`` digest keeps the matches it chose; a retry sends those same
  matches (minus any that closed or were dismissed since) and writes no second
  notification.
* The row is written, with its notification, before the email goes out, in its
  own transaction. If the process dies after the provider accepted the email
  but before ``sent`` is recorded, a retry sends it again with the same
  ``Message-ID``. That is the one at-least-once window.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import MatchFeedbackAction, MatchRecord, MatchStatus, MatchTrigger
from app.contracts.enums import DigestStatus
from app.core.auth_models import User
from app.core.db import session_scope
from app.core.email import EmailSender, EmailSendError, get_email_sender
from app.delivery.digest import notifications
from app.delivery.digest.config import get_digest_config
from app.delivery.digest.render import DigestItem, render, strip_citation
from app.delivery.digest.schedule import get_or_create_settings
from app.delivery.digest.zones import local_date
from app.delivery.models import Digest
from app.jobs import service as jobs_service
from app.matching import service as matching_service
from app.matching.models import MatchFeedback
from app.people import service as people_service

logger = logging.getLogger(__name__)

NOTIFICATION_KIND = "digest"
DISMISSING = (MatchFeedbackAction.DISMISSED.value, MatchFeedbackAction.NOT_FOR_ME.value)
KEPT_SCAN_LIMIT = 200


@dataclass(frozen=True)
class DigestOutcome:
    digest_id: uuid.UUID | None
    status: DigestStatus | None  # None: the digest is switched off
    match_ids: list[uuid.UUID]
    emailed: bool = False


async def _dismissed(session: AsyncSession, match_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not match_ids:
        return set()
    rows = await session.scalars(
        select(MatchFeedback.match_id).where(
            MatchFeedback.match_id.in_(match_ids), MatchFeedback.action.in_(DISMISSING)
        )
    )
    return set(rows.all())


async def _sendable(session: AsyncSession, matches: list[MatchRecord]) -> list[DigestItem]:
    """The matches still worth sending, in the given order: job open, not dismissed."""
    dismissed = await _dismissed(session, [m.id for m in matches])
    jobs = {j.id: j for j in await jobs_service.get_many(session, [m.job_id for m in matches])}
    items = []
    for m in matches:
        job = jobs.get(m.job_id)
        if m.id in dismissed or job is None or not job.is_open:
            continue
        items.append(DigestItem(match=m, job=job))
    return items


async def choose(
    session: AsyncSession, profile_id: uuid.UUID, day: date, limit: int
) -> list[DigestItem]:
    """Kept matches not sent in any earlier digest, not dismissed, job open, best first."""
    kept = await matching_service.list_matches(
        session, profile_id, status=MatchStatus.KEPT, limit=KEPT_SCAN_LIMIT
    )
    sent_before: set[uuid.UUID] = set()
    for ids in await session.scalars(
        select(Digest.match_ids).where(
            Digest.profile_id == profile_id,
            Digest.status == DigestStatus.SENT.value,
            Digest.digest_date != day,
        )
    ):
        sent_before.update(ids)
    fresh = [m for m in kept if m.id not in sent_before]
    items: list[DigestItem] = []
    # Check in small pages so a long list of closed jobs does not stop the digest.
    for start in range(0, len(fresh), limit * 3):
        items += await _sendable(session, fresh[start : start + limit * 3])
        if len(items) >= limit:
            break
    return items[:limit]


async def _reload(
    session: AsyncSession, profile_id: uuid.UUID, ids: list[uuid.UUID]
) -> list[DigestItem]:
    kept = await matching_service.list_matches(
        session, profile_id, status=MatchStatus.KEPT, limit=KEPT_SCAN_LIMIT
    )
    by_id = {m.id: m for m in kept}
    return await _sendable(session, [by_id[i] for i in ids if i in by_id])


def _payload(digest: Digest, items: list[DigestItem]) -> dict[str, object]:
    count = len(items)
    return {
        "digest_id": str(digest.id),
        "date": digest.digest_date.isoformat(),
        "count": count,
        "message": "No matches today"
        if count == 0
        else f"{count} new {'match' if count == 1 else 'matches'} today",
        "matches": [
            {
                "match_id": str(i.match.id),
                "job_id": str(i.job.id),
                "title": i.job.title,
                "company": i.job.company.name,
                "label": i.match.label.value if i.match.label else None,
                "headline_reason": strip_citation(i.match.headline_reason),
            }
            for i in items
        ],
    }


async def _email_address(
    session: AsyncSession, user_id: uuid.UUID, contact: str | None
) -> str | None:
    if contact:
        return contact
    user = await session.get(User, user_id)
    return user.email if user is not None else None


async def run_digest(
    profile_id: uuid.UUID,
    day: date | None = None,
    *,
    sender: EmailSender | None = None,
    run_matching: bool = True,
    now: datetime | None = None,
) -> DigestOutcome:
    """Build and send one digest. Raises ``EmailSendError`` after recording ``failed``."""
    now = now or datetime.now(UTC)
    config = get_digest_config()
    sender = sender or get_email_sender()

    async with session_scope() as session:
        profile = await people_service.get_profile(session, profile_id)
        settings = await get_or_create_settings(session, profile_id, profile.country, now)
        day = day or local_date(now, settings.timezone)
        existing = await session.scalar(
            select(Digest).where(Digest.profile_id == profile_id, Digest.digest_date == day)
        )
        if existing is not None and existing.status != DigestStatus.FAILED.value:
            return DigestOutcome(existing.id, DigestStatus(existing.status), existing.match_ids)
        if existing is None and not settings.enabled:
            return DigestOutcome(None, None, [])

    if existing is None and run_matching:
        try:
            async with session_scope() as session:
                await matching_service.run_for_profile(session, profile_id, MatchTrigger.DAILY)
        except Exception:
            # Still send what earlier runs found; the next morning runs matching again.
            logger.exception("digest: matching run failed", extra={"profile_id": str(profile_id)})

    async with session_scope() as session:
        if existing is None:
            items = await choose(session, profile_id, day, config.max_matches)
            status = DigestStatus.FAILED if items else DigestStatus.EMPTY
            inserted = await session.scalar(
                insert(Digest)
                .values(
                    profile_id=profile_id,
                    digest_date=day,
                    match_ids=[i.match.id for i in items],
                    status=status.value,
                    error="not sent yet" if items else None,
                )
                .on_conflict_do_nothing(index_elements=["profile_id", "digest_date"])
                .returning(Digest.id)
            )
            if inserted is None:  # another run won the race; let it finish
                raise RuntimeError(f"digest {profile_id} {day} is being written by another run")
            digest = await session.get(Digest, inserted)
            assert digest is not None
            await notifications.notify(
                session, profile.user_id, NOTIFICATION_KIND, _payload(digest, items)
            )
        else:
            digest = await session.get(Digest, existing.id)
            assert digest is not None
            items = await _reload(session, profile_id, digest.match_ids)
            if not items:
                digest.status = DigestStatus.EMPTY.value
                digest.match_ids = []
                digest.error = None
        digest_id, final = digest.id, DigestStatus(digest.status)
        to = await _email_address(session, profile.user_id, profile.contact.email)

    if final is DigestStatus.EMPTY:
        return DigestOutcome(digest_id, final, [])

    match_ids = [i.match.id for i in items]
    if to is None:
        await _record(digest_id, DigestStatus.FAILED, "no email address", match_ids)
        return DigestOutcome(digest_id, DigestStatus.FAILED, match_ids)

    message = render(
        digest_id=digest_id,
        profile_id=profile_id,
        to=to,
        name=profile.contact.full_name,
        day=day,
        items=items,
    )
    try:
        await sender.send(message)
    except Exception as exc:
        await _record(digest_id, DigestStatus.FAILED, f"{type(exc).__name__}: {exc}", match_ids)
        if isinstance(exc, EmailSendError):
            raise
        raise EmailSendError(str(exc)) from exc
    await _record(digest_id, DigestStatus.SENT, None, match_ids)
    return DigestOutcome(digest_id, DigestStatus.SENT, match_ids, emailed=True)


async def _record(
    digest_id: uuid.UUID, status: DigestStatus, error: str | None, match_ids: list[uuid.UUID]
) -> None:
    async with session_scope() as session:
        digest = await session.get(Digest, digest_id)
        if digest is None:
            return
        digest.status = status.value
        digest.error = error[:2000] if error else None
        digest.match_ids = match_ids
        if status is DigestStatus.SENT:
            digest.sent_at = datetime.now(UTC)
