"""``/api/admin``: read-only views for users with the admin role (P3-S8).

Organizations and hires have their own admin routes (``/api/companies/admin``,
``/api/admin/hires``); these two only read.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import UserRole
from app.core.auth import CurrentUser, require_role
from app.core.db import get_session
from app.jobs import service as jobs_service
from app.llm import budget

router = APIRouter(prefix="/admin", tags=["admin"])
DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
Admin = Annotated[CurrentUser, Depends(require_role(UserRole.ADMIN))]


class SpendRow(BaseModel):
    session: str
    purpose: str
    calls: int
    cost_usd: float
    last_at: datetime | None


class SpendOut(BaseModel):
    rows: list[SpendRow]
    total_usd: float
    limit_usd: float
    left_usd: float


class SourceRow(BaseModel):
    kind: str
    status: str
    count: int
    last_run_at: datetime | None


class FailingSource(BaseModel):
    kind: str
    board_token: str | None
    last_run_at: datetime | None
    last_error: str


class IngestionOut(BaseModel):
    sources: list[SourceRow]
    failing: list[FailingSource]
    open_jobs: int
    new_last_day: int
    new_last_week: int
    closed_last_week: int
    checked_at: datetime


@router.get("/spend", response_model=SpendOut)
async def spend(admin: Admin) -> SpendOut:
    """The OpenAI spend ledger by session and purpose, the total and the hard limit."""
    return SpendOut.model_validate(await budget.summary())


@router.get("/ingestion", response_model=IngestionOut)
async def ingestion(admin: Admin, session: DbSession) -> IngestionOut:
    """Job sources by kind and status, failing sources, and job counts."""
    return IngestionOut.model_validate(await jobs_service.ingestion_health(session))
