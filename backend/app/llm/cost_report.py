"""Cost report: cost, calls, tokens and latency from ``llm_calls``.

    uv run python -m app.llm.cost_report                       # by purpose, model, day
    uv run python -m app.llm.cost_report --by purpose --since 2026-11-01
    uv run python -m app.llm.cost_report --eval-run <eval run id>

The ``total`` line is the plain sum of ``llm_calls.cost_usd`` over the same
filter, so it always equals what a direct SQL sum would give. Cached calls
are counted as calls and cost nothing (``cached`` column).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, Integer, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.db import dispose_engine, session_scope
from app.llm.models import LlmCall

GROUPS = ("purpose", "model", "day")


@dataclass(frozen=True)
class CostRow:
    key: tuple[str, ...]
    calls: int
    cached: int
    errors: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    avg_latency_ms: int
    p95_latency_ms: int


@dataclass(frozen=True)
class CostReport:
    group_by: tuple[str, ...]
    rows: list[CostRow]
    total: CostRow


def _filters(
    since: date | None, until: date | None, eval_run_id: uuid.UUID | None
) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if since is not None:
        where.append(LlmCall.created_at >= datetime(since.year, since.month, since.day, tzinfo=UTC))
    if until is not None:
        end = datetime(until.year, until.month, until.day, tzinfo=UTC) + timedelta(days=1)
        where.append(LlmCall.created_at < end)
    if eval_run_id is not None:
        where.append(LlmCall.meta["eval_run_id"].astext == str(eval_run_id))
    return where


def _aggregates() -> list[Any]:
    cached = LlmCall.meta["cached"].astext == "true"
    return [
        func.count(),
        func.count().filter(cached),
        func.count().filter(LlmCall.status != "ok"),
        func.coalesce(func.sum(LlmCall.input_tokens), 0),
        func.coalesce(func.sum(LlmCall.output_tokens), 0),
        func.coalesce(func.sum(LlmCall.cost_usd), 0),
        cast(func.coalesce(func.avg(LlmCall.latency_ms), 0), Integer),
        cast(
            func.coalesce(func.percentile_cont(0.95).within_group(LlmCall.latency_ms), 0), Integer
        ),
    ]


def _row(key: tuple[str, ...], values: Any) -> CostRow:
    calls, cached, errors, tin, tout, cost, avg, p95 = values
    return CostRow(key, calls, cached, errors, int(tin), int(tout), Decimal(cost), avg, p95)


async def build_report(
    session: AsyncSession,
    *,
    group_by: tuple[str, ...] = GROUPS,
    since: date | None = None,
    until: date | None = None,
    eval_run_id: uuid.UUID | None = None,
) -> CostReport:
    columns: dict[str, Any] = {
        "purpose": LlmCall.purpose,
        "model": LlmCall.model,
        "day": cast(LlmCall.created_at, Date),
    }
    unknown = [g for g in group_by if g not in columns]
    if unknown:
        raise ValueError(f"cannot group by {unknown}; choose from {GROUPS}")
    keys = [columns[g] for g in group_by]
    where = _filters(since, until, eval_run_id)
    result = await session.execute(
        select(*keys, *_aggregates()).where(*where).group_by(*keys).order_by(*keys)
    )
    rows = [_row(tuple(str(v) for v in r[: len(keys)]), r[len(keys) :]) for r in result.all()]
    total = (await session.execute(select(*_aggregates()).where(*where))).one()
    return CostReport(group_by, rows, _row(("total",), total))


def format_report(report: CostReport) -> str:
    headers = [
        *report.group_by,
        "calls",
        "cached",
        "errors",
        "in tok",
        "out tok",
        "cost $",
        "avg ms",
        "p95 ms",
    ]

    def cells(row: CostRow) -> list[str]:
        key = list(row.key) + [""] * (len(report.group_by) - len(row.key))
        return [
            *key,
            str(row.calls),
            str(row.cached),
            str(row.errors),
            str(row.input_tokens),
            str(row.output_tokens),
            f"{row.cost_usd:.6f}",
            str(row.avg_latency_ms),
            str(row.p95_latency_ms),
        ]

    table = [headers, *(cells(r) for r in report.rows), cells(report.total)]
    widths = [max(len(r[i]) for r in table) for i in range(len(headers))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)) for r in table]
    lines.insert(1, "  ".join("-" * w for w in widths))
    lines.insert(len(lines) - 1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


async def _main(args: argparse.Namespace) -> None:
    try:
        async with session_scope() as session:
            report = await build_report(
                session,
                group_by=tuple(args.by.split(",")),
                since=args.since,
                until=args.until,
                eval_run_id=args.eval_run,
            )
        sys.stdout.write(format_report(report) + "\n")
    finally:
        await dispose_engine()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="cost_report", description=__doc__.splitlines()[0])
    parser.add_argument("--by", default=",".join(GROUPS), help="comma list of purpose,model,day")
    parser.add_argument("--since", type=date.fromisoformat, help="first day, YYYY-MM-DD (UTC)")
    parser.add_argument("--until", type=date.fromisoformat, help="last day, YYYY-MM-DD (UTC)")
    parser.add_argument("--eval-run", type=uuid.UUID, help="only calls made by this eval run")
    asyncio.run(_main(parser.parse_args(argv)))


if __name__ == "__main__":
    main()
