"""The cost report adds up to the llm_calls table."""

from __future__ import annotations

import argparse
import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.cost_report import _main, build_report, format_report
from app.llm.models import LlmCall


def _call(purpose: str, model: str, cost: str | None, **meta: object) -> LlmCall:
    return LlmCall(
        kind="chat",
        purpose=purpose,
        provider="openai",
        model=model,
        input_tokens=100,
        output_tokens=10,
        cost_usd=Decimal(cost) if cost is not None else None,
        latency_ms=200,
        status="ok",
        request_hash="h" * 64,
        meta=dict(meta),
    )


async def test_totals_equal_the_table(db: AsyncSession) -> None:
    run = uuid.uuid4()
    db.add_all(
        [
            _call("match.judge", "gpt-6.2-sol", "0.010000", eval_run_id=str(run)),
            _call("match.judge", "gpt-6.2-sol", "0.000000", eval_run_id=str(run), cached=True),
            _call("jobs.enrich", "gpt-6-luna", "0.000500"),
            _call("embed", "Qwen", None),
        ]
    )
    await db.commit()
    report = await build_report(db)
    expected = await db.scalar(select(func.sum(LlmCall.cost_usd)))
    assert report.total.cost_usd == expected == Decimal("0.0105")
    assert report.total.calls == 4 and report.total.cached == 1
    assert sum(r.cost_usd for r in report.rows) == report.total.cost_usd
    assert {r.key[0] for r in report.rows} == {"match.judge", "jobs.enrich", "embed"}

    only_run = await build_report(db, group_by=("purpose",), eval_run_id=run)
    assert only_run.total.calls == 2 and only_run.total.cost_usd == Decimal("0.01")
    assert "total" in format_report(only_run)


async def test_cli_prints(db: AsyncSession, capsys: object) -> None:
    db.add(_call("x", "gpt-6.2-sol", "0.001"))
    await db.commit()
    await _main(argparse.Namespace(by="purpose", since=None, until=None, eval_run=None))
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "x" in out and "0.001000" in out
