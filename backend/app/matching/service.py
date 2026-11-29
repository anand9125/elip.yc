"""The public interface of the `matching` module.

Other modules call these functions and nothing else in this package. The
signatures are final (see ``app/contracts/README.md``). The funnel itself is in
``funnel.py``; this file only delegates.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    FunnelCounts,
    MatchFeedbackAction,
    MatchRecord,
    MatchRunResult,
    MatchStatus,
    MatchSubjectKind,
    MatchTrigger,
)
from app.core import userdata
from app.core.errors import NotFoundError
from app.core.queue import enqueue
from app.matching import funnel, store
from app.matching.models import Match, MatchFeedback, MatchHistory, MatchRun, TrackedApplication

# Feedback that takes a match out of the person's list (digest, agent).
DISMISSING = (MatchFeedbackAction.DISMISSED, MatchFeedbackAction.NOT_FOR_ME)


async def run_for_profile(
    session: AsyncSession, profile_id: uuid.UUID, trigger: MatchTrigger
) -> MatchRunResult:
    """Run the funnel for one person: find the jobs that fit them.

    Stores kept and ruled-out matches (updating existing rows and keeping the
    old version in ``match_history``) and one ``match_runs`` row. When nothing
    changed since the last run it does no work and returns ``skipped=True``.

    Raises ``NotFoundError`` when there is no such profile.
    """
    return await funnel.run_profile(session, profile_id, trigger)


async def run_for_job(
    session: AsyncSession, job_id: uuid.UUID, trigger: MatchTrigger
) -> MatchRunResult:
    """Run the funnel for one job: find the people who fit it.

    The same funnel with the job as the subject and profiles as the
    candidates. Only profiles the job's company may see are considered.

    Raises ``NotFoundError`` when there is no such job.
    """
    return await funnel.run_job(session, job_id, trigger)


async def list_matches(
    session: AsyncSession,
    profile_id: uuid.UUID,
    *,
    status: MatchStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[MatchRecord]:
    """A person's stored matches, best first. ``status`` narrows to kept or ruled out."""
    return await store.list_for_profile(
        session, profile_id, status=status, limit=limit, offset=offset
    )


async def start_profile_run(
    session: AsyncSession,
    profile_id: uuid.UUID,
    trigger: MatchTrigger = MatchTrigger.ON_DEMAND,
    *,
    notify: bool = False,
) -> uuid.UUID:
    """Create a run row and queue the run in the caller's transaction. Returns the run id.

    The caller checks the profile exists and belongs to the person. The run
    happens when the transaction commits and a worker picks it up. With
    ``notify``, the person gets an in-app notification with the counts when the
    run finishes (L2: the agent says it will tell them, and does).
    """
    from app.matching.tasks import run_for_profile_task

    run = await store.create_run(session, MatchSubjectKind.PROFILE, profile_id, trigger)
    task_args: dict[str, Any] = {
        "profile_id": str(profile_id),
        "trigger": trigger.value,
        "run_id": str(run.id),
    }
    if notify:
        task_args["notify"] = True
    await enqueue(session, run_for_profile_task, lock=f"match:profile:{profile_id}", **task_args)
    return run.id


@dataclass(frozen=True)
class RunOutcome:
    """Where one run stands, for the agent's follow-up."""

    run_id: uuid.UUID
    finished_at: datetime | None
    failed: bool
    counts: FunnelCounts

    @property
    def summary(self) -> str:
        """ "2 kept, 34 set aside", in the person's words."""
        return done_message(self.counts)


def done_message(counts: FunnelCounts) -> str:
    kept = f"{counts.kept} kept" if counts.kept != 1 else "1 kept"
    return f"{kept}, {counts.ruled_out} set aside"


async def run_outcome(session: AsyncSession, run_id: uuid.UUID) -> RunOutcome | None:
    """A run's state and counts; None when there is no such run."""
    run = await session.get(MatchRun, run_id)
    if run is None:
        return None
    return RunOutcome(
        run_id=run.id,
        finished_at=run.finished_at,
        failed=run.error is not None,
        counts=store.read_counts(run),
    )


NOTIFICATION_KIND = "match_run_done"


async def notify_run_done(session: AsyncSession, run_id: uuid.UUID) -> uuid.UUID | None:
    """Tell the person their match search is done, with the counts. In the caller's
    transaction; returns the notification id, or None when the run is not a
    finished profile run."""
    from app.delivery import service as delivery_service
    from app.people import service as people_service

    run = await session.get(MatchRun, run_id)
    if run is None or run.finished_at is None or run.subject_kind != MatchSubjectKind.PROFILE:
        return None
    profile = await people_service.get_profile(session, run.subject_id)
    counts = store.read_counts(run)
    if run.error is not None:
        message = "Your match search did not finish. Try again from Matches."
    else:
        message = f"Your match search is done: {done_message(counts)}"
    return await delivery_service.notify(
        session,
        profile.user_id,
        NOTIFICATION_KIND,
        {
            "message": message,
            "run_id": str(run.id),
            "kept": counts.kept,
            "ruled_out": counts.ruled_out,
            "held_back": counts.held_back,
            "failed": run.error is not None,
        },
    )


async def get_match(session: AsyncSession, match_id: uuid.UUID) -> MatchRecord:
    """One stored match. Raises ``NotFoundError`` when there is none."""
    row = await session.get(Match, match_id)
    if row is None:
        raise NotFoundError("No such match.")
    return store.to_record(row)


async def find_match(
    session: AsyncSession, profile_id: uuid.UUID, job_id: uuid.UUID
) -> MatchRecord | None:
    """The stored match for this person and job, or None."""
    row = await session.scalar(
        select(Match).where(Match.profile_id == profile_id, Match.job_id == job_id)
    )
    return store.to_record(row) if row is not None else None


async def record_feedback(
    session: AsyncSession,
    *,
    match_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    action: MatchFeedbackAction,
    reason: str | None = None,
) -> uuid.UUID:
    """Save, dismiss, applied or "not for me" on one match. Returns the feedback id.

    The caller checks the match belongs to the person. Raises ``NotFoundError``
    when there is no such match.
    """
    if await session.get(Match, match_id) is None:
        raise NotFoundError("No such match.")
    row = MatchFeedback(
        match_id=match_id,
        actor_id=actor_id,
        action=action.value,
        reason=(reason or "").strip()[:2000] or None,
    )
    session.add(row)
    await session.flush()
    return row.id


async def feedback_history(
    session: AsyncSession, match_id: uuid.UUID
) -> list[tuple[MatchFeedbackAction, datetime]]:
    """Every feedback action on one match with its time, oldest first."""
    rows = await session.execute(
        select(MatchFeedback.action, MatchFeedback.created_at)
        .where(MatchFeedback.match_id == match_id)
        .order_by(MatchFeedback.created_at, MatchFeedback.id)
    )
    return [(MatchFeedbackAction(row[0]), row[1]) for row in rows]


async def latest_feedback_at(
    session: AsyncSession, match_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    """When the newest feedback on each of these matches was given."""
    if not match_ids:
        return {}
    rows = await session.execute(
        select(MatchFeedback.match_id, func.max(MatchFeedback.created_at))
        .where(MatchFeedback.match_id.in_(list(match_ids)))
        .group_by(MatchFeedback.match_id)
    )
    return {row[0]: row[1] for row in rows}


async def latest_feedback(
    session: AsyncSession, match_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, MatchFeedbackAction]:
    """The newest feedback action on each of these matches (matches with none are absent)."""
    latest: dict[uuid.UUID, MatchFeedbackAction] = {}
    if not match_ids:
        return latest
    rows = await session.execute(
        select(MatchFeedback.match_id, MatchFeedback.action)
        .where(MatchFeedback.match_id.in_(list(match_ids)))
        .order_by(MatchFeedback.created_at, MatchFeedback.id)
    )
    for match_id, action in rows:
        latest[match_id] = MatchFeedbackAction(action)
    return latest


async def dismissed_match_ids(
    session: AsyncSession, match_ids: Sequence[uuid.UUID]
) -> set[uuid.UUID]:
    """Those of ``match_ids`` the person ever dismissed or marked "not for me"."""
    if not match_ids:
        return set()
    rows = await session.scalars(
        select(MatchFeedback.match_id).where(
            MatchFeedback.match_id.in_(list(match_ids)),
            MatchFeedback.action.in_([a.value for a in DISMISSING]),
        )
    )
    return set(rows)


# --- export and delete (B37) --------------------------------------------------------


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """``matches`` (with reasons and history), ``match_runs`` and ``feedback``.

    ``feedback`` holds every row on the person's matches and every row they wrote.
    """
    from app.people import service as people_service

    profile_ids = await people_service.profile_ids_for_user(session, user_id)
    records: list[MatchRecord] = []
    for pid in profile_ids:
        for status in (MatchStatus.KEPT, MatchStatus.RULED_OUT):
            offset = 0
            while True:
                page = await store.list_for_profile(
                    session, pid, status=status, limit=200, offset=offset
                )
                records += page
                if len(page) < 200:
                    break
                offset += 200
    match_ids = [m.id for m in records]
    history = await userdata.rows(
        session,
        select(MatchHistory)
        .where(MatchHistory.match_id.in_(match_ids))
        .order_by(MatchHistory.created_at),
    )
    by_match: dict[str, list[dict[str, Any]]] = {}
    for h in history:
        by_match.setdefault(h["match_id"], []).append(h)
    return {
        "matches": [
            {**m.model_dump(mode="json"), "history": by_match.get(str(m.id), [])} for m in records
        ],
        "match_runs": await userdata.rows(
            session,
            select(MatchRun)
            .where(
                MatchRun.subject_kind == MatchSubjectKind.PROFILE.value,
                MatchRun.subject_id.in_(list(profile_ids)),
            )
            .order_by(MatchRun.created_at),
        ),
        "feedback": await userdata.rows(
            session,
            select(MatchFeedback)
            .where((MatchFeedback.match_id.in_(match_ids)) | (MatchFeedback.actor_id == user_id))
            .order_by(MatchFeedback.created_at),
        ),
        "tracked_applications": await userdata.rows(
            session,
            select(TrackedApplication)
            .where(TrackedApplication.user_id == user_id)
            .order_by(TrackedApplication.created_at),
        ),
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Delete the person's matches (history and feedback go with them) and runs.

    Feedback the person wrote on someone else's match loses its author.
    """
    from app.people import service as people_service

    out = userdata.Deletion()
    pids = await people_service.profile_ids_for_user(session, user_id)
    if pids:
        out.entity_ids += list(
            await session.scalars(select(Match.id).where(Match.profile_id.in_(pids)))
        )
        await session.execute(delete(Match).where(Match.profile_id.in_(pids)))
        # Runs have no foreign key to the profile.
        await session.execute(
            delete(MatchRun).where(
                MatchRun.subject_kind == MatchSubjectKind.PROFILE.value,
                MatchRun.subject_id.in_(pids),
            )
        )
    await session.execute(
        update(MatchFeedback).where(MatchFeedback.actor_id == user_id).values(actor_id=None)
    )
    await session.execute(delete(TrackedApplication).where(TrackedApplication.user_id == user_id))
    return out


async def match_ids_for_profiles(
    session: AsyncSession, profile_ids: Sequence[uuid.UUID]
) -> list[uuid.UUID]:
    """Every stored match id for these profiles (account deletion cleans references)."""
    if not profile_ids:
        return []
    return list(
        await session.scalars(select(Match.id).where(Match.profile_id.in_(list(profile_ids))))
    )
