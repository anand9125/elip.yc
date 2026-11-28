"""A caller can learn what its own calls cost (P1-S6 change request 2)."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts.enums import LlmCallKind
from app.llm.recorder import CallRecord, record_call


def _record(purpose: str, cost: str) -> CallRecord:
    return CallRecord(
        kind=LlmCallKind.STRUCTURED,
        purpose=purpose,
        provider="fake",
        model="m",
        request_hash="h",
        cost_usd=Decimal(cost),
    )


async def test_cost_scope_counts_calls_in_the_block_and_its_tasks(db: AsyncSession) -> None:
    await record_call(_record("before", "1"))
    with llm.cost_scope() as outer:
        await record_call(_record("a", "0.25"))
        with llm.cost_scope() as inner:
            await asyncio.gather(
                *(asyncio.create_task(record_call(_record("b", "0.5"))) for _ in range(2))
            )
    await record_call(_record("after", "1"))
    assert (inner.calls, inner.cost_usd) == (2, Decimal("1.0"))
    assert (outer.calls, outer.cost_usd) == (3, Decimal("1.25"))
    assert outer.by_purpose == {"a": Decimal("0.25"), "b": Decimal("1.0")}
