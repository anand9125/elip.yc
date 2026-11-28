"""HTTP routes for the `matching` module. Mounted at `/api/matching` by `app.main`.

* ``POST /matching/profiles/{profile_id}/runs`` starts a run (a queue task)
  and returns its id; ``GET /matching/runs/{run_id}`` reads its progress.
* ``GET /matching/profiles/{profile_id}/matches`` lists kept and ruled-out
  matches, best first, paginated.
* ``POST /matching/jobs/{job_id}/runs`` starts a run from a job (admins only
  until the company side exists).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    FunnelCounts,
    MatchRecord,
    MatchStatus,
    MatchSubjectKind,
    MatchTrigger,
    UserRole,
)
from app.core.auth import CurrentUser, get_current_user, require_role
from app.core.db import get_session
from app.core.errors import ForbiddenError, NotFoundError
from app.core.queue import enqueue
from app.matching import store
from app.matching.models import MatchRun
from app.matching.sources import get_sources

router = APIRouter(prefix="/matching", tags=["matching"])

Session = Annotated[AsyncSession, Depends(get_session)]
User = Annotated[CurrentUser, Depends(get_current_user)]
Admin = Annotated[CurrentUser, Depends(require_role(UserRole.ADMIN))]


class StartRun(BaseModel):
    trigger: MatchTrigger = MatchTrigger.ON_DEMAND


class RunStatus(BaseModel):
    run_id: uuid.UUID
    subject_kind: MatchSubjectKind
    subject_id: uuid.UUID
    trigger: MatchTrigger
    state: Literal["running", "done", "skipped", "failed"]
    stage: str | None
    counts: FunnelCounts
    cost_usd: float
    duration_ms: int | None
    started_at: datetime
    finished_at: datetime | None
    error: str | None


class MatchPage(BaseModel):
    items: list[MatchRecord]
    limit: int
    offset: int


def _status(run: MatchRun) -> RunStatus:
    if run.error:
        state: Literal["running", "done", "skipped", "failed"] = "failed"
    elif run.finished_at is None:
        state = "running"
    elif run.skipped:
        state = "skipped"
    else:
        state = "done"
    stage = (run.counts or {}).get("stage")
    return RunStatus(
        run_id=run.id,
        subject_kind=MatchSubjectKind(run.subject_kind),
        subject_id=run.subject_id,
        trigger=MatchTrigger(run.trigger),
        state=state,
        stage=str(stage) if stage else ("queued" if state == "running" else None),
        counts=store.read_counts(run),
        cost_usd=float(run.cost_usd or 0),
        duration_ms=run.duration_ms,
        started_at=run.started_at,
        finished_at=run.finished_at,
        error=run.error,
    )


async def _check_owner(session: AsyncSession, user: CurrentUser, profile_id: uuid.UUID) -> None:
    profile = await get_sources().get_profile(session, profile_id)  # NotFoundError -> 404
    if user.role is not UserRole.ADMIN and profile.user_id != user.id:
        raise ForbiddenError("This is not your profile.")


@router.post("/profiles/{profile_id}/runs", status_code=202)
async def start_profile_run(
    profile_id: uuid.UUID, session: Session, user: User, body: StartRun | None = None
) -> RunStatus:
    """Start a match run for a profile. Poll ``GET /matching/runs/{run_id}``."""
    from app.matching.tasks import run_for_profile_task

    await _check_owner(session, user, profile_id)
    trigger = (body or StartRun()).trigger
    run = await store.create_run(session, MatchSubjectKind.PROFILE, profile_id, trigger)
    await enqueue(
        session,
        run_for_profile_task,
        lock=f"match:profile:{profile_id}",
        profile_id=str(profile_id),
        trigger=trigger.value,
        run_id=str(run.id),
    )
    return _status(run)


@router.post("/jobs/{job_id}/runs", status_code=202)
async def start_job_run(
    job_id: uuid.UUID, session: Session, user: Admin, body: StartRun | None = None
) -> RunStatus:
    """Start a match run from a job, to find people. Admins only for now."""
    from app.matching.tasks import run_for_job_task

    await get_sources().get_job(session, job_id)  # NotFoundError -> 404
    trigger = (body or StartRun()).trigger
    run = await store.create_run(session, MatchSubjectKind.JOB, job_id, trigger)
    await enqueue(
        session,
        run_for_job_task,
        lock=f"match:job:{job_id}",
        job_id=str(job_id),
        trigger=trigger.value,
        run_id=str(run.id),
    )
    return _status(run)


@router.get("/runs/{run_id}")
async def get_run(run_id: uuid.UUID, session: Session, user: User) -> RunStatus:
    """A run's progress: its stage and the counts so far."""
    run = await session.get(MatchRun, run_id)
    if run is None:
        raise NotFoundError("No such run.")
    if run.subject_kind == MatchSubjectKind.PROFILE.value:
        await _check_owner(session, user, run.subject_id)
    elif user.role is not UserRole.ADMIN:
        raise ForbiddenError()
    return _status(run)


@router.get("/profiles/{profile_id}/matches")
async def list_profile_matches(
    profile_id: uuid.UUID,
    session: Session,
    user: User,
    status: MatchStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MatchPage:
    """Kept and ruled-out matches for a profile, best first."""
    await _check_owner(session, user, profile_id)
    items = await store.list_for_profile(
        session, profile_id, status=status, limit=limit, offset=offset
    )
    return MatchPage(items=items, limit=limit, offset=offset)
