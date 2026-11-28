"""Scorers on hand-made cases."""

from __future__ import annotations

from typing import Any

from app.evals.dataset import Case
from app.evals.scorers import (
    DealbreakerHardFailures,
    FieldMatch,
    LabelAgreement,
    ProfileGrounding,
    ProfileMatch,
    ReasonGrounding,
    f1,
    fuzzy_recall,
)


def case(expected: dict[str, Any], input: dict[str, Any] | None = None, **kw: Any) -> Case:
    return Case(id="c", input=input or {}, expected=expected, **kw)


def test_set_helpers() -> None:
    assert f1(set(), set()) == 1.0
    assert f1({"a"}, set()) == 0.0
    assert round(f1({"a", "b"}, {"a", "c"}), 3) == 0.5
    assert fuzzy_recall({"python", "sql"}, {"python 3", "postgres"}) == 0.5
    assert fuzzy_recall(set(), {"x"}) is None


async def test_field_match_counts_invented_values() -> None:
    scorer = FieldMatch(
        exact=["work_mode", "role_type"],
        numeric=["salary_min"],
        sets=["country_codes"],
        recall=["skills"],
    )
    expected = {
        "work_mode": None,
        "role_type": "sales",
        "salary_min": 100000,
        "country_codes": ["DE"],
        "skills": ["SQL"],
    }
    good = await scorer.score(
        case(expected),
        {
            "work_mode": None,
            "role_type": "Sales",
            "salary_min": 100500,
            "country_codes": ["DE"],
            "skills": ["sql", "dbt"],
        },
    )
    assert good.metrics["field_accuracy"] == 1.0 and good.metrics["invented"] == 0 and good.passed
    guess = await scorer.score(
        case(expected),
        {
            "work_mode": "remote",
            "role_type": "sales",
            "salary_min": None,
            "country_codes": [],
            "skills": [],
        },
    )
    assert guess.metrics["work_mode_accuracy"] == 0.0
    assert guess.metrics["invented"] == 1
    assert not guess.passed
    agg = scorer.aggregate([good, guess])
    assert agg["invented_values"] == 1 and agg["invented_rate"] == 0.5
    assert agg["role_type_accuracy"] == 1.0


async def test_profile_match_partial_case_scores_only_given_fields() -> None:
    expected = {
        "contact": {"full_name": "Ravi Menon"},
        "experiences": [{"company": "Kestrel", "title": "Data Engineer"}],
    }
    actual = {
        "contact": {"full_name": "ravi  menon", "email": "x@y"},
        "seniority": "mid",
        "experiences": [{"company": "Kestrel", "title": "Data Engineer", "start_date": None}],
    }
    s = await ProfileMatch().score(case(expected, partial=True), actual)
    assert s.metrics["scalar_accuracy"] == 1.0
    assert s.metrics["experience_f1"] == 1.0
    assert "skills_f1" not in s.metrics


async def test_grounding_catches_invented_employer_and_date() -> None:
    text = "Mei Lin\nAccount Manager, Brightline Media (2021 - Present)\nclients: Google"
    ok = {
        "contact": {"full_name": "Mei Lin"},
        "experiences": [
            {"company": "Brightline Media", "title": "Account Manager", "start_date": "2021-03-01"}
        ],
    }
    bad = {
        "experiences": [
            {"company": "Google", "title": "Account Manager", "start_date": "2019-01-01"}
        ],
        "skills": [{"name": "Kotlin"}],
    }
    c = case({}, {"text": text})
    assert (await ProfileGrounding().score(c, ok)).passed
    s = await ProfileGrounding().score(c, bad)
    assert not s.passed
    # Google appears in the text (as a client), so only the 2019 date and Kotlin are ungrounded.
    assert s.metrics["ungrounded"] == 2
    assert any("2019" in u for u in s.details["ungrounded"])


async def test_label_agreement_and_confusion() -> None:
    scorer = LabelAgreement()
    a = await scorer.score(
        case({"label": "fit", "difficulty": "clear"}), {"status": "kept", "label": "stretch"}
    )
    b = await scorer.score(
        case({"label": "ruled_out", "difficulty": "borderline"}), {"status": "ruled_out"}
    )
    c = await scorer.score(case({"label": "strong_fit", "difficulty": "clear"}), None)
    assert a.metrics["label_within_one"] == 1.0 and a.metrics["label_accuracy"] == 0.0
    assert b.metrics["clear_label_accuracy"] is None and b.passed
    agg = scorer.aggregate([a, b, c])
    assert agg["confusion"] == {
        "ruled_out": {"ruled_out": 1},
        "fit": {"stretch": 1},
        "strong_fit": {"error": 1},
    }
    assert agg["status_accuracy"] == round(2 / 3, 4)


async def test_hard_failures() -> None:
    scorer = DealbreakerHardFailures()
    db = {"label": "ruled_out", "dealbreaker_broken": True, "dealbreaker": "no fintech"}
    kept = await scorer.score(case(db), {"status": "kept", "label": "fit"})
    out = await scorer.score(case(db), {"status": "ruled_out"})
    other = await scorer.score(
        case({"label": "fit", "dealbreaker_broken": False}), {"status": "kept"}
    )
    agg = scorer.aggregate([kept, out, other])
    assert agg["hard_failures"] == 1 and agg["dealbreaker_recall"] == 0.5
    assert other.passed is None


async def test_reason_grounding() -> None:
    inputs = {
        "profile": {
            "skills": [{"name": "Python"}, {"name": "Kafka"}],
            "current_title": "Backend engineer",
        },
        "preferences": [{"statement": "Hybrid or remote please", "value": ["hybrid"]}],
        "job": {
            "title": "Platform Engineer",
            "company": {"name": "Acme"},
            "locations": ["Berlin"],
            "description": "We need Rust and Kubernetes.",
        },
    }
    actual = {
        "status": "kept",
        "reasons": ["Python and Kafka backend experience", "Loves gardening and chess"],
        "gaps": ["No Rust or Kubernetes"],
    }
    s = await ReasonGrounding().score(case({}, inputs), actual)
    assert s.metrics["reasons_grounded"] == 0.5
    assert s.metrics["gaps_grounded"] == 1.0
    assert s.details["ungrounded_reasons"] == ["Loves gardening and chess"]


async def test_reason_quality_grader_sees_the_jobs_structured_fields(db: Any) -> None:
    """The grader is shown the job as the judge is (P2-S8), so a board-stated salary
    or work mode in a reason is not graded as invented."""
    from app.evals.dataset import load_dataset
    from app.evals.scorers import ReasonQuality
    from app.llm import gateway

    case = next(c for c in load_dataset("match", "v2").cases if c.input["job"].get("work_mode"))
    gateway.fake_llm.on_structured(
        "eval.reason_quality",
        {"specificity": 4, "accuracy": 4, "usefulness": 4, "overall": 4, "problems": []},
    )
    verdict = {"status": "kept", "label": "fit", "headline_reason": "x", "reasons": ["y"]}
    score = await ReasonQuality().score(case, verdict)
    assert score.metrics["reason_quality"] == 4.0
    prompt = gateway.fake_llm.requests[-1].messages[-1]["content"]
    assert f"Work mode: {case.input['job']['work_mode']}" in prompt
    assert "Posting:" in prompt
