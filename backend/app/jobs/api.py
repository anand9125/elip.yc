"""HTTP routes for the `jobs` module. Mounted at `/api/jobs` by `app.main`."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import JobRecord, JobSearchFilters, JobSearchHit
from app.contracts.base import Contract
from app.core import ratelimit
from app.core.auth import CurrentUser, get_current_user
from app.core.db import get_session
from app.jobs import service

router = APIRouter(prefix="/jobs", tags=["jobs"])


class JobSearchRequest(Contract):
    query: str | None = Field(default=None, max_length=500)
    filters: JobSearchFilters = Field(default_factory=JobSearchFilters)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000)


class JobSearchResponse(Contract):
    hits: list[JobSearchHit]
    total: int  # jobs that pass the filters (before ranking)
    limit: int
    offset: int


# L3: signed in only. A query is embedded (a paid call), so an anonymous caller
# could spend the budget; each person also gets a per-minute cap.
SignedIn = Annotated[CurrentUser, Depends(get_current_user)]


@router.post("/search", response_model=JobSearchResponse)
async def search(
    body: JobSearchRequest,
    session: Annotated[AsyncSession, Depends(get_session, scope="function")],
    user: SignedIn,
) -> JobSearchResponse:
    """Search open jobs by meaning and keywords, with hard filters."""
    ratelimit.job_search_per_user.hit(str(user.id))
    hits = await service.search(
        session, query=body.query, filters=body.filters, limit=body.limit, offset=body.offset
    )
    total = await service.count(session, body.filters)
    return JobSearchResponse(hits=hits, total=total, limit=body.limit, offset=body.offset)


@router.get("/search", response_model=JobSearchResponse)
async def search_get(
    session: Annotated[AsyncSession, Depends(get_session, scope="function")],
    q: Annotated[str | None, Query(max_length=500)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    *,
    user: SignedIn,
) -> JobSearchResponse:
    """The same search with only a query string (no filters)."""
    return await search(JobSearchRequest(query=q, limit=limit, offset=offset), session, user)


@router.get("/{job_id}", response_model=JobRecord)
async def get_job(
    job_id: uuid.UUID,
    session: Annotated[AsyncSession, Depends(get_session, scope="function")],
    _: SignedIn,
) -> JobRecord:
    """One job, open or closed."""
    return await service.get(session, job_id)
