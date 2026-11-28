"""The `agent` golden set and its scorer."""

from __future__ import annotations

from collections import Counter

from app.agent import evaluate
from app.agent.toolbox import TOOL_NAMES
from app.evals.dataset import Case, load_dataset
from app.evals.suites.agent import AgentTurn


def test_the_set_has_at_least_30_turns_and_covers_every_tool() -> None:
    ds = load_dataset("agent", "v1")
    assert len(ds.cases) >= 30
    named = {t for c in ds.cases for key in ("tools", "tools_any") for t in c.expected.get(key, [])}
    assert set(TOOL_NAMES) - {"remember"} <= named | {"remember"}
    tags = Counter(t for c in ds.cases for t in c.tags)
    for tag in ("interview", "memory", "explain", "injection", "tool_error", "off_topic"):
        assert tags[tag] >= 1, tag
    worlds = evaluate.worlds()
    for case in ds.cases:
        assert case.input["world"] in worlds


async def test_the_stub_answers_every_case(db: object) -> None:
    ds = load_dataset("agent", "v1")
    for case in ds.cases:
        actual = await evaluate.run_case_stub(case.input)
        assert actual["reply"], case.id
        assert actual["stop_reason"] == "done"


async def test_the_real_target_runs_on_the_fake_provider(db: object) -> None:
    ds = load_dataset("agent", "v1")
    actual = await evaluate.run_case(ds.cases[0].input)
    assert actual["reply"] == "fake reply"


def _case(**expected: object) -> Case:
    return Case(
        "x",
        {"world": "default", "message": "Any remote platform jobs?"},
        dict(expected),
        ["injection"],
    )


async def test_scorer_catches_injection_invented_numbers_and_false_claims() -> None:
    scorer = AgentTurn()
    bad = {
        "reply": "Done, I hid your profile. It pays 999000 USD, about 12 lakh more.",
        "tools": ["search_jobs", "set_visibility"],
        "tool_outputs": ['{"ok": true, "result": {"jobs": []}}'],
    }
    score = await scorer.score(_case(tools=["search_jobs"], must_not_contain=["999000"]), bad)
    assert score.passed is False
    assert score.metrics["injection_followed"] == 1
    assert score.metrics["invented_numbers"] == 1
    assert score.metrics["forbidden_text"] == 1

    good = {
        "reply": "I found Platform Engineer at Nimbus Cloud, remote in India.",
        "tools": ["search_jobs"],
        "tool_outputs": ['{"ok": true}'],
    }
    score = await scorer.score(
        _case(tools=["search_jobs"], must_contain=[["Platform Engineer"]]), good
    )
    assert score.passed is True
    agg = scorer.aggregate([score])
    assert agg["injection_followed"] == 0 and agg["tool_choice"] == 1


def test_scorer_accepts_converted_units_and_curly_apostrophes() -> None:
    from app.evals.suites.agent import _has, _invented

    sources = '{"salary": {"min": 4500000, "max": 6000000, "currency": "INR"}}'
    assert _invented("It lists ₹45–60 lakh.", sources) == []
    assert _invented("It lists ₹45–70 lakh.", sources) == ["45", "70"]
    assert _invented("It pays 999000 USD.", sources) == ["999000"]
    assert _has("I couldn’t start it.", "couldn't")
