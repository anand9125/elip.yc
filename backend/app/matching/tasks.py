"""Background tasks for the `matching` module: one queue task per run.

Both tasks are idempotent. Running one twice is safe: an unchanged run is
skipped, and every judged pair is cached, so a retry after a failure part way
through only judges the pairs it had not finished.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.contracts import FunnelCounts, MatchTrigger
from app.core.db import session_scope
from app.core.queue import DEFAULT_RETRY, queue_app
from app.matching import funnel, store
from app.matching.models import MatchRun


def _progress_writer(run_id: uuid.UUID | None) -> funnel.Progress | None:
    """Write each stage's counts to the run row in its own transaction, so the API sees them."""
    if run_id is None:
        return None

    async def write(stage: str, counts: FunnelCounts) -> None:
        if stage in ("done", "skipped"):
            return  # the run's own transaction writes the final state
        async with session_scope() as session:
            run = await session.get(MatchRun, run_id)
            if run is not None and run.finished_at is None:
                store.write_counts(run, counts, stage)

    return write


async def _restart(run_id: uuid.UUID | None) -> None:
    """A retry starts the same run row afresh."""
    if run_id is None:
        return
    async with session_scope() as session:
        run = await session.get(MatchRun, run_id)
        if run is not None:
            run.started_at = datetime.now(UTC)
            run.finished_at = None
            run.error = None


async def _record_error(run_id: uuid.UUID | None, error: BaseException) -> None:
    if run_id is None:
        return
    async with session_scope() as session:
        run = await session.get(MatchRun, run_id)
        if run is not None and run.finished_at is None:
            run.error = f"{type(error).__name__}: {error}"[:2000]
            run.finished_at = datetime.now(UTC)


@queue_app.task(name="matching.run_for_profile", queue="default", retry=DEFAULT_RETRY)
async def run_for_profile_task(
    profile_id: str, trigger: str = MatchTrigger.ON_DEMAND.value, run_id: str | None = None
) -> None:
    rid = uuid.UUID(run_id) if run_id else None
    options = funnel.RunOptions(run_id=rid, progress=_progress_writer(rid))
    await _restart(rid)
    try:
        async with session_scope() as session:
            await funnel.run_profile(session, uuid.UUID(profile_id), MatchTrigger(trigger), options)
    except Exception as exc:
        await _record_error(rid, exc)
        raise


@queue_app.task(name="matching.run_for_job", queue="default", retry=DEFAULT_RETRY)
async def run_for_job_task(
    job_id: str, trigger: str = MatchTrigger.ON_DEMAND.value, run_id: str | None = None
) -> None:
    rid = uuid.UUID(run_id) if run_id else None
    options = funnel.RunOptions(run_id=rid, progress=_progress_writer(rid))
    await _restart(rid)
    try:
        async with session_scope() as session:
            await funnel.run_job(session, uuid.UUID(job_id), MatchTrigger(trigger), options)
    except Exception as exc:
        await _record_error(rid, exc)
        raise
