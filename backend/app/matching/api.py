"""HTTP routes for the `matching` module. Mounted at `/api/matching` by `app.main`.

* ``POST /matching/profiles/{profile_id}/runs`` starts a run (a queue task)
  and returns its id; ``GET /matching/runs/{run_id}`` reads its progress.
* ``GET /matching/profiles/{profile_id}/matches`` lists kept and ruled-out
  matches, best first, paginated.
* ``GET /matching/profiles/{profile_id}/runs/latest`` is the newest run, so a
  page can resume showing it.
* ``POST /matching/matches/{match_id}/feedback`` records save, dismiss,
  applied or "not for me" (``match_feedback``).
* ``POST /matching/jobs/{job_id}/runs`` starts a run from a job (admins only
  until the company side exists).

Each listed match carries a small card of its job (company, title, place,
work mode, link), the rule that ruled it out when one did, and the person's
latest feedback on it, so the web app needs no second request per match.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    FunnelCounts,
    MatchFeedbackAction,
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
from app.matching.models import Match, MatchFeedback, MatchRun
from app.matching.sources import get_sources

router = APIRouter(prefix="/matching", tags=["matching"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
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


class JobCard(BaseModel):
    """What a match card shows about its job."""

    id: uuid.UUID
    title: str
    company_name: str
    company_domain: str | None
    locations: list[str]
    country_codes: list[str]
    work_mode: str | None
    seniority: str | None
    industry: str | None
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    url: str | None
    closed: bool


class RuleRef(BaseModel):
    """The person's rule that ruled a job out, in their own words."""

    id: uuid.UUID
    statement: str
    dimension: str


class MatchView(MatchRecord):
    job: JobCard | None = None
    rule: RuleRef | None = None
    feedback: MatchFeedbackAction | None = None  # the person's latest action on it


class MatchPage(BaseModel):
    items: list[MatchView]
    limit: int
    offset: int


class FeedbackIn(BaseModel):
    action: MatchFeedbackAction
    reason: str | None = None


class FeedbackOut(BaseModel):
    match_id: uuid.UUID
    action: MatchFeedbackAction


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
    return MatchPage(items=await _views(session, profile_id, items), limit=limit, offset=offset)


async def _views(
    session: AsyncSession, profile_id: uuid.UUID, items: list[MatchRecord]
) -> list[MatchView]:
    src = get_sources()
    jobs = {j.id: j for j in await src.get_jobs(session, [m.job_id for m in items])}
    rules = {p.id: p for p in await src.list_active_preferences(session, profile_id)}
    latest: dict[uuid.UUID, MatchFeedbackAction] = {}
    if items:
        rows = await session.execute(
            select(MatchFeedback.match_id, MatchFeedback.action)
            .where(MatchFeedback.match_id.in_([m.id for m in items]))
            .order_by(MatchFeedback.created_at, MatchFeedback.id)
        )
        for match_id, action in rows:
            latest[match_id] = MatchFeedbackAction(action)
    views = []
    for m in items:
        job = jobs.get(m.job_id)
        rule = rules.get(m.ruled_out_by) if m.ruled_out_by else None
        views.append(
            MatchView(
                **m.model_dump(),
                job=None
                if job is None
                else JobCard(
                    id=job.id,
                    title=job.title,
                    company_name=job.company.name,
                    company_domain=job.company.domain,
                    locations=list(job.locations),
                    country_codes=[str(c) for c in job.country_codes],
                    work_mode=job.work_mode.value if job.work_mode else None,
                    seniority=job.seniority.value if job.seniority else None,
                    industry=job.company.industry.value
                    if job.company.industry
                    else (job.industry.value if job.industry else None),
                    salary_min=job.salary_min,
                    salary_max=job.salary_max,
                    salary_currency=str(job.salary_currency) if job.salary_currency else None,
                    url=job.url,
                    closed=job.closed_at is not None,
                ),
                rule=None
                if rule is None
                else RuleRef(id=rule.id, statement=rule.statement, dimension=rule.dimension.value),
                feedback=latest.get(m.id),
            )
        )
    return views


@router.get("/profiles/{profile_id}/runs/latest")
async def latest_profile_run(profile_id: uuid.UUID, session: Session, user: User) -> RunStatus:
    """The newest run for a profile (running or finished). 404 when there is none."""
    await _check_owner(session, user, profile_id)
    run = await session.scalar(
        select(MatchRun)
        .where(
            MatchRun.subject_kind == MatchSubjectKind.PROFILE.value,
            MatchRun.subject_id == profile_id,
        )
        .order_by(MatchRun.started_at.desc(), MatchRun.id.desc())
        .limit(1)
    )
    if run is None:
        raise NotFoundError("No run yet.")
    return _status(run)


@router.post("/matches/{match_id}/feedback", status_code=201)
async def add_feedback(
    match_id: uuid.UUID, body: FeedbackIn, session: Session, user: User
) -> FeedbackOut:
    """Save, dismiss, mark applied, or say "not for me" about one match."""
    match = await session.get(Match, match_id)
    if match is None:
        raise NotFoundError("No such match.")
    await _check_owner(session, user, match.profile_id)
    session.add(
        MatchFeedback(
            match_id=match.id,
            actor_id=user.id,
            action=body.action.value,
            reason=(body.reason or "").strip()[:2000] or None,
        )
    )
    await session.flush()
    return FeedbackOut(match_id=match.id, action=body.action)
