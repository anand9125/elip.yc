"""Printing runs, and comparing two runs of the same suite."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from app.core.db import session_scope
from app.evals.models import EvalResult, EvalRun
from app.evals.runner import RunSummary


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") if value else "0"
    return str(value)


def table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip() for r in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def format_summary(summary: RunSummary) -> str:
    stub = " (stub)" if summary.used_stub else ""
    head = [
        f"suite {summary.suite}  dataset {summary.dataset_version}  run {summary.run_id}",
        f"target {summary.target}{stub}  provider {summary.provider}",
        f"cases {summary.cases}  passed {summary.cases_passed}  errors {summary.errors}  "
        f"llm calls {summary.llm_calls}  cost ${summary.cost_usd:.6f}  {summary.duration_s}s",
        "",
    ]
    rules = {t.metric: t for t in summary.thresholds}
    rows = [["metric", "value", "threshold", "result"]]
    for metric, value in summary.metrics.items():
        if isinstance(value, dict):
            continue
        rule = rules.get(metric)
        verdict = (
            "" if rule is None else {True: "pass", False: "FAIL", None: "missing"}[rule.passed]
        )
        rows.append([metric, _fmt(value), rule.rule if rule else "", verdict])
    for metric, rule in rules.items():
        if metric not in summary.metrics:
            rows.append([metric, "-", rule.rule, "missing"])
    out = [*head, table(rows)]
    confusion = summary.metrics.get("confusion")
    if isinstance(confusion, dict):
        labels = ["ruled_out", "stretch", "fit", "strong_fit", "error"]
        grid = [["expected \\ actual", *labels]]
        for expected, counts in confusion.items():
            grid.append([expected, *(str(counts.get(a, 0)) for a in labels)])
        out += ["", "confusion (rows: human label, columns: target)", table(grid)]
    out += ["", f"RESULT: {summary.status.value.upper()}"]
    return "\n".join(out)


@dataclass
class Comparison:
    a: EvalRun
    b: EvalRun
    rows: list[list[str]]
    flipped: list[tuple[str, bool | None, bool | None]]
    comparable: bool
    note: str


async def latest_runs(suite: str, n: int = 2) -> list[EvalRun]:
    async with session_scope() as session:
        result = await session.scalars(
            select(EvalRun)
            .where(EvalRun.suite == suite, EvalRun.status != "running")
            .order_by(EvalRun.started_at.desc())
            .limit(n)
        )
        return list(result)


async def compare(a_id: uuid.UUID, b_id: uuid.UUID) -> Comparison:
    """Metric by metric, B minus A, and the cases whose pass/fail changed."""
    async with session_scope() as session:
        a = await session.get_one(EvalRun, a_id)
        b = await session.get_one(EvalRun, b_id)
        results: dict[uuid.UUID, dict[str, bool | None]] = {}
        for run_id in (a_id, b_id):
            found = await session.scalars(select(EvalResult).where(EvalResult.run_id == run_id))
            results[run_id] = {r.case_id: r.passed for r in found}
    comparable = a.suite == b.suite and a.dataset_version == b.dataset_version
    note = (
        "same suite and dataset version: comparable"
        if comparable
        else f"NOT comparable: {a.suite} {a.dataset_version} vs {b.suite} {b.dataset_version}"
    )
    if comparable and a.options.get("dataset_sha256") != b.options.get("dataset_sha256"):
        note += " (warning: the dataset file changed without a new version)"
    rows = [["metric", "A", "B", "B - A"]]
    for metric in sorted(set(a.metrics) | set(b.metrics)):
        va, vb = a.metrics.get(metric), b.metrics.get(metric)
        if isinstance(va, dict) or isinstance(vb, dict):
            continue
        delta = ""
        if isinstance(va, int | float) and isinstance(vb, int | float):
            delta = f"{vb - va:+.4f}".rstrip("0").rstrip(".")
        rows.append(
            [
                metric,
                _fmt(va) if va is not None else "-",
                _fmt(vb) if vb is not None else "-",
                delta,
            ]
        )
    ra, rb = results[a_id], results[b_id]
    flipped = [
        (cid, ra.get(cid), rb.get(cid))
        for cid in sorted(set(ra) | set(rb))
        if ra.get(cid) != rb.get(cid)
    ]
    return Comparison(a, b, rows, flipped, comparable, note)


def format_comparison(c: Comparison) -> str:
    out = [
        f"A {c.a.id}  {c.a.started_at:%Y-%m-%d %H:%M}  target {c.a.target}  status {c.a.status}",
        f"B {c.b.id}  {c.b.started_at:%Y-%m-%d %H:%M}  target {c.b.target}  status {c.b.status}",
        f"suite {c.a.suite}  dataset A {c.a.dataset_version}  B {c.b.dataset_version}: {c.note}",
        "",
        table(c.rows),
        "",
    ]
    if c.flipped:
        out.append(f"{len(c.flipped)} case(s) changed (A -> B):")
        names = {True: "pass", False: "fail", None: "absent"}
        out += [f"  {cid}: {names[x]} -> {names[y]}" for cid, x, y in c.flipped]
    else:
        out.append("no case changed pass/fail")
    return "\n".join(out)
