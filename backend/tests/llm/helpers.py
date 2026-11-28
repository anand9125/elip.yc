from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.models import LlmCall


async def llm_calls(db: AsyncSession) -> Sequence[LlmCall]:
    await db.rollback()  # see rows committed by the gateway's own transactions
    return (await db.scalars(select(LlmCall).order_by(LlmCall.created_at, LlmCall.id))).all()
