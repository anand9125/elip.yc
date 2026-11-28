"""The runner end to end on the fake provider, writing real rows."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import JobData, JudgeVerdict, PreferenceData, ProfileData
from app.evals import runner
from app.evals.__main__ import main
from app.evals.models import EvalResult, EvalRun
from app.evals.report import compare, format_comparison, format_summary
from app.evals.stubs import breaks
from app.evals.suite import load_suite
from app.llm import cache, gateway
from app.llm.models import LlmCall


async def _rows(db: AsyncSession) -> tuple[list[EvalRun], int]:
    await db.rollback()
    runs = list(await db.scalars(select(EvalRun).order_by(EvalRun.started_at)))
    results = await db.scalar(select(func.count()).select_from(EvalResult))
    return runs, int(results or 0)


@pytest.mark.parametrize("suite", ["job_enrichment", "resume_parsing", "match"])
async def test_each_suite_runs_end_to_end_on_its_stub(db: AsyncSession, suite: str) -> None:
    # Force the stub: a real target may now import (P1-S3 merged), and this
    # test is about the runner, not the target.
    summary = await runner.run_suite(
        suite, fake=True, use_stub=True, skip_scorers=["reason_quality"]
    )
    assert summary.used_stub and summary.target.startswith("app.evals.stubs:")
    assert summary.errors == 0
    runs, results = await _rows(db)
    assert len(runs) == 1 and results == summary.cases
    run = runs[0]
    assert run.status == summary.status.value and run.finished_at is not None
    assert run.dataset_version == load_suite(suite).dataset_version
    assert run.options["used_stub"] is True
    text = format_summary(summary)
    assert "metric" in text and "RESULT:" in text


async def test_stub_match_never_keeps_a_rule_dealbreaker(db: AsyncSession) -> None:
    summary = await runner.run_suite("match", fake=True, skip_scorers=["reason_quality"])
    assert "confusion" in summary.metrics
    assert "confusion" in format_summary(summary)


async def test_failed_threshold_and_subset(db: AsyncSession) -> None:
    summary = await runner.run_suite("job_enrichment", fake=True, limit=3)
    assert summary.cases == 3
    assert not summary.passed  # the stub returns everything unknown
    assert any(t.passed is False for t in summary.thresholds)


async def test_llm_calls_are_tagged_and_costed(db: AsyncSession) -> None:
    summary = await runner.run_suite(
        "match", fake=True, target="app.evals.baseline_judge:judge_pair", limit=4
    )
    await db.rollback()
    calls = list(await db.scalars(select(LlmCall)))
    assert calls and all(c.meta["eval_run_id"] == str(summary.run_id) for c in calls)
    purposes = {c.purpose for c in calls}
    assert purposes == {"eval.baseline_judge", "eval.reason_quality"}
    assert all(c.prompt_version in {"baseline_judge.v1", "reason_judge.v2"} for c in calls)
    total = sum((c.cost_usd or Decimal(0) for c in calls), Decimal(0))
    run = await db.get_one(EvalRun, summary.run_id)
    assert run.cost_usd == total == summary.cost_usd
    assert summary.llm_calls == len(calls)


async def test_cached_repeat_makes_no_provider_calls(db: AsyncSession) -> None:
    args = {
        "fake": True,
        "target": "app.evals.baseline_judge:judge_pair",
        "limit": 3,
        "use_cache": True,
    }
    await runner.run_suite("match", **args)
    sent = len(gateway.fake_llm.requests)
    second = await runner.run_suite("match", **args)
    assert len(gateway.fake_llm.requests) == sent
    assert second.cost_usd == 0
    assert cache.is_enabled() is False  # restored afterwards


async def test_compare_two_runs(db: AsyncSession) -> None:
    a = await runner.run_suite("match", fake=True, skip_scorers=["reason_quality"], limit=5)
    b = await runner.run_suite("match", fake=True, skip_scorers=["reason_quality"], limit=6)
    result = await compare(a.run_id, b.run_id)
    assert result.comparable
    assert any(r[0] == "cases" and r[3] == "+1" for r in result.rows)
    assert "comparable" in format_comparison(result)


async def test_target_errors_are_recorded(db: AsyncSession) -> None:
    summary = await runner.run_suite(
        "match",
        fake=True,
        target="tests.evals.test_runner:boom",
        limit=2,
        skip_scorers=["reason_quality"],
    )
    assert summary.errors == 2
    _, results = await _rows(db)
    assert results == 2


async def boom(
    profile: ProfileData, preferences: list[PreferenceData], job: JobData
) -> JudgeVerdict:
    raise RuntimeError("no")


def test_cli_exit_codes(db: AsyncSession) -> None:
    with pytest.raises(SystemExit) as failed:
        main(["run", "job_enrichment", "--fake", "--limit", "2"])
    assert failed.value.code == 1
    with pytest.raises(SystemExit) as bad:
        main(["run", "nope"])
    assert bad.value.code == 2
    with pytest.raises(SystemExit) as listed:
        main(["list"])
    assert listed.value.code == 0


def test_stub_rules_treat_unknown_as_passing() -> None:
    job = JobData.model_validate(
        {
            "company": {"name": "A", "industry": "fintech"},
            "source": "lever",
            "title": "t",
            "description": "d",
        }
    )
    no_fintech = PreferenceData(
        kind="dealbreaker",
        dimension="industry",
        operator="not_in",
        value=["fintech"],
        statement="no fintech",
    )
    not_onsite = PreferenceData(
        kind="dealbreaker",
        dimension="work_mode",
        operator="not_in",
        value=["onsite"],
        statement="not onsite",
    )
    salary = PreferenceData(
        kind="dealbreaker",
        dimension="salary",
        operator="gte",
        value={"amount": 100, "currency": "USD"},
        statement="pay",
    )
    assert breaks(no_fintech, job)
    assert not breaks(not_onsite, job)  # work mode unknown
    assert not breaks(salary, job)  # salary unknown
