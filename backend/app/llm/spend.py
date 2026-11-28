"""Spend totals read from ``llm_calls``, for modules outside ``app.llm``."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.models import LlmCall


async def recorded_spend(
    session: AsyncSession,
    *,
    purpose: str | None = None,
    since: datetime | None = None,
    eval_run_id: str | None = None,
) -> tuple[Decimal, int]:
    """``(cost in US dollars, call count)`` of the recorded calls that match every filter."""
    query = select(func.coalesce(func.sum(LlmCall.cost_usd), 0), func.count())
    if purpose is not None:
        query = query.where(LlmCall.purpose == purpose)
    if since is not None:
        query = query.where(LlmCall.created_at >= since)
    if eval_run_id is not None:
        query = query.where(LlmCall.meta["eval_run_id"].astext == eval_run_id)
    cost, count = (await session.execute(query)).one()
    return Decimal(cost or 0), int(count)
