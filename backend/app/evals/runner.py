"""The eval runner: dataset → target → scorers → ``eval_runs`` / ``eval_results``.

:func:`run_suite` is the whole thing; the CLI in ``app.evals.__main__`` wraps it.
Every LLM call made during a run (by the target or by an LLM scorer) is tagged
with ``meta.eval_run_id``, so the run's cost is the sum of those rows.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app import llm
from app.contracts import EvalRunStatus
from app.core.db import session_scope
from app.evals.dataset import Case, load_dataset
from app.evals.models import EvalResult, EvalRun
from app.evals.scorers import CaseScore, Scorer, build_scorer
from app.evals.suite import Suite, load_suite, resolve
from app.llm import cache, gateway

logger = logging.getLogger(__name__)


@dataclass
class CaseOutcome:
    case: Case
    actual: dict[str, Any] | None
    error: str | None
    latency_ms: int
    scores: dict[str, CaseScore] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        if self.error is not None:
            return False
        opinions = [s.passed for s in self.scores.values() if s.passed is not None]
        return all(opinions) if opinions else True

    def metrics(self) -> dict[str, Any]:
        merged: dict[str, Any] = {"latency_ms": self.latency_ms}
        for score in self.scores.values():
            merged.update({k: v for k, v in score.metrics.items() if v is not None})
            merged.update({k: v for k, v in score.details.items() if v})
        return merged


@dataclass
class ThresholdResult:
    metric: str
    value: Any
    rule: str
    passed: bool | None  # None: the metric is missing
    why: str


@dataclass
class RunSummary:
    run_id: uuid.UUID
    suite: str
    dataset_version: str
    target: str
    used_stub: bool
    provider: str
    status: EvalRunStatus
    metrics: dict[str, Any]
    thresholds: list[ThresholdResult]
    cases: int
    cases_passed: int
    errors: int
    cost_usd: Decimal
    llm_calls: int
    duration_s: float

    @property
    def passed(self) -> bool:
        return self.status is EvalRunStatus.PASSED


def choose_target(suite: Suite, override: str | None, use_stub: bool) -> tuple[str, bool]:
    """The target path to run and whether it is the stub.

    Order: an explicit override, then the configured real target if it imports,
    then the stub. A real target that is missing falls back to the stub with a
    warning, because in this wave the real targets are built on other branches.
    """
    if override:
        resolve(override)
        return override, override == suite.stub_target
    if use_stub:
        return suite.stub_target, True
    try:
        resolve(suite.target)
    except (ImportError, AttributeError) as exc:
        logger.warning("target %s is not available (%s); using the stub", suite.target, exc)
        return suite.stub_target, True
    return suite.target, False


def install_fake_replies() -> None:
    """Canned replies for the evals' own LLM purposes on the fake provider."""
    from app.contracts import JudgeVerdict, MatchLabel, MatchStatus
    from app.evals.baseline_judge import PURPOSE as BASELINE
    from app.evals.scorers import REASON_JUDGE_PURPOSE, ReasonRating

    gateway.fake_llm.on_structured(
        BASELINE,
        JudgeVerdict(
            status=MatchStatus.KEPT,
            label=MatchLabel.STRETCH,
            headline_reason="fake verdict",
            reasons=["fake reason"],
        ),
    )
    gateway.fake_llm.on_structured(
        REASON_JUDGE_PURPOSE,
        ReasonRating(specificity=3, accuracy=3, usefulness=3, overall=3),
    )


async def _call(
    target: Callable[..., Any], adapter: Any, case: Case, timeout: float
) -> tuple[dict[str, Any] | None, str | None, int]:
    started = time.perf_counter()
    try:
        args, kwargs = adapter.build_call(case.input)
        result = target(*args, **kwargs)
        if inspect.isawaitable(result):
            result = await asyncio.wait_for(result, timeout)
        actual = adapter.to_actual(result)
        return actual, None, int((time.perf_counter() - started) * 1000)
    except Exception as exc:
        logger.warning("case %s failed: %s", case.id, exc)
        return (
            None,
            f"{type(exc).__name__}: {exc}"[:2000],
            int((time.perf_counter() - started) * 1000),
        )


async def _score(scorers: dict[str, Scorer], outcome: CaseOutcome) -> None:
    for name, scorer in scorers.items():
        try:
            outcome.scores[name] = await scorer.score(outcome.case, outcome.actual)
        except Exception as exc:
            logger.warning("scorer %s failed on %s: %s", name, outcome.case.id, exc)
            outcome.scores[name] = CaseScore({}, None, {"scorer_error": str(exc)[:500]})


async def _run_cost(run_id: uuid.UUID) -> tuple[Decimal, int]:
    async with session_scope() as session:
        return await llm.recorded_spend(session, eval_run_id=str(run_id))


async def run_suite(
    name: str,
    *,
    ids: list[str] | None = None,
    tags: list[str] | None = None,
    limit: int | None = None,
    target: str | None = None,
    use_stub: bool = False,
    fake: bool = False,
    use_cache: bool | None = None,
    concurrency: int | None = None,
    skip_scorers: list[str] | None = None,
    dataset_version: str | None = None,
    progress: Callable[[CaseOutcome], Awaitable[None] | None] | None = None,
) -> RunSummary:
    """Run one suite and store it. Returns the summary (also printed by the CLI).

    ``dataset_version`` runs another version of the suite's dataset (``"v1"``)
    with the same target, scorers and thresholds; the default is the suite's.
    """
    suite = load_suite(name)
    dataset = load_dataset(suite.dataset, dataset_version or suite.dataset_version)
    cases = dataset.select(ids=ids, tags=tags, limit=limit)
    target_path, used_stub = choose_target(suite, target, use_stub)
    target_fn = resolve(target_path)
    adapter = __import__(suite.adapter, fromlist=["build_call"])
    scorers = {
        spec.name: build_scorer(spec.name, spec.params)
        for spec in suite.scorers
        if spec.name not in (skip_scorers or [])
    }

    previous_provider = None
    if fake:
        previous_provider = gateway._chat_provider  # restore exactly what was set
        gateway.set_chat_provider(gateway.fake_llm)
        install_fake_replies()
    if use_cache is not None:
        cache.set_enabled(use_cache)
    provider = gateway.get_chat_provider().name
    options = {
        "provider": provider,
        "cache": cache.is_enabled(),
        "ids": ids,
        "tags": tags,
        "limit": limit,
        "cases": len(cases),
        "used_stub": used_stub,
        "concurrency": concurrency or suite.concurrency,
        "suite_sha256": suite.sha256,
        "dataset_sha256": dataset.sha256,
        "scorers": list(scorers),
    }

    async with session_scope() as session:
        run = EvalRun(
            suite=suite.name,
            dataset_version=dataset.version,
            target=target_path,
            model=llm.resolve_model("smart") if provider != "fake" else "fake",
            status=EvalRunStatus.RUNNING.value,
            thresholds={
                t.metric: {"min": t.min, "max": t.max, "why": t.why} for t in suite.thresholds
            },
            options=options,
            started_at=datetime.now(UTC),
        )
        session.add(run)
        await session.flush()
        run_id = run.id

    started = time.perf_counter()
    semaphore = asyncio.Semaphore(concurrency or suite.concurrency)
    outcomes: list[CaseOutcome] = []

    async def one(case: Case) -> None:
        async with semaphore:
            actual, error, latency = await _call(target_fn, adapter, case, suite.timeout_seconds)
            outcome = CaseOutcome(case, actual, error, latency)
            await _score(scorers, outcome)
            outcomes.append(outcome)
            if progress is not None:
                maybe = progress(outcome)
                if inspect.isawaitable(maybe):
                    await maybe

    status = EvalRunStatus.ERROR
    error_text: str | None = None
    metrics: dict[str, Any] = {}
    checks: list[ThresholdResult] = []
    try:
        # Eval cases are labelled fixtures, not people: B34 does not apply to them.
        with llm.tagged(eval_run_id=str(run_id), eval_suite=suite.name), cache.fixture_data():
            await asyncio.gather(*(one(c) for c in cases))
        outcomes.sort(key=lambda o: o.case.id)
        for name_, scorer in scorers.items():
            metrics.update(
                scorer.aggregate([o.scores[name_] for o in outcomes if name_ in o.scores])
            )
        errors = sum(1 for o in outcomes if o.error)
        metrics["cases"] = len(outcomes)
        metrics["errors"] = errors
        metrics["error_rate"] = round(errors / len(outcomes), 4) if outcomes else 0.0
        metrics["case_pass_rate"] = (
            round(sum(o.passed for o in outcomes) / len(outcomes), 4) if outcomes else 0.0
        )
        for t in suite.thresholds:
            checks.append(
                ThresholdResult(
                    t.metric,
                    metrics.get(t.metric),
                    t.describe(),
                    t.check(metrics.get(t.metric)),
                    t.why,
                )
            )
        failed = any(c.passed is False for c in checks)
        status = EvalRunStatus.FAILED if failed else EvalRunStatus.PASSED
    except Exception as exc:
        error_text = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        cost, calls = await _run_cost(run_id)
        metrics["cost_usd"] = float(cost)
        metrics["llm_calls"] = calls
        async with session_scope() as session:
            run = await session.get_one(EvalRun, run_id)
            run.status = status.value
            run.metrics = metrics
            run.cost_usd = cost
            run.finished_at = datetime.now(UTC)
            run.error = error_text
            for o in outcomes:
                session.add(
                    EvalResult(
                        run_id=run_id,
                        case_id=o.case.id,
                        passed=o.passed,
                        metrics=o.metrics(),
                        expected=o.case.expected,
                        actual=o.actual,
                        error=o.error,
                    )
                )
        if fake:
            gateway.set_chat_provider(previous_provider)
        if use_cache is not None:
            cache.set_enabled(None)

    return RunSummary(
        run_id=run_id,
        suite=suite.name,
        dataset_version=dataset.version,
        target=target_path,
        used_stub=used_stub,
        provider=provider,
        status=status,
        metrics=metrics,
        thresholds=checks,
        cases=len(outcomes),
        cases_passed=sum(o.passed for o in outcomes),
        errors=sum(1 for o in outcomes if o.error),
        cost_usd=cost,
        llm_calls=calls,
        duration_s=round(time.perf_counter() - started, 1),
    )
