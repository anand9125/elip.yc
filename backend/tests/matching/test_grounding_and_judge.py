"""Grounding in code, and the judge's post-processing (override, unknowns)."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import MatchLabel, MatchStatus, PreferenceData, ProfileData, SkillData
from app.matching import grounding
from app.matching.grounding import Cited, SourceKind
from app.matching.judge import (
    PROMPT_VERSION,
    PURPOSE,
    JudgeOutput,
    build_messages,
    finish,
    judge_pair,
    load_prompt,
)
from tests.matching.test_dealbreakers import job

PROFILE = ProfileData(
    headline="Senior backend engineer, payments",
    summary="Eight years building ledgers in Go and Python.",
    skills=[SkillData(name="Go"), SkillData(name="PostgreSQL")],
)
PREFS = [
    PreferenceData(
        kind="dealbreaker",
        dimension="industry",
        operator="not_in",
        value=["fintech"],
        statement="I'm done with fintech.",
    ),
    PreferenceData(
        kind="preference",
        dimension="work_mode",
        operator="in",
        value=["remote"],
        weight=0.8,
        statement="Remote would be ideal.",
    ),
]


def raw(**overrides: Any) -> JudgeOutput:
    base: dict[str, Any] = {
        "status": "kept",
        "label": "fit",
        "headline_reason": "Strong backend match.",
        "reasons": [
            {"claim": "Go ledgers", "source": "profile", "quote": "building ledgers in Go"},
            {"claim": "Wants remote", "source": "preference", "quote": "Remote would be ideal"},
            {"claim": "Made up", "source": "profile", "quote": "led a team of 400"},
        ],
        "gaps": [
            {"claim": "Kafka", "quote": "Kafka at scale"},
            {"claim": "Made up", "quote": "a PhD in physics"},
        ],
        "to_check": ["Is there on-call?"],
        "appeal": "Ledger work again.",
        "ruled_out_reason": None,
        "broken_rule": None,
    }
    base.update(overrides)
    return JudgeOutput.model_validate(base)


def test_cited_round_trip() -> None:
    item = Cited('Built "ledgers"', SourceKind.PROFILE, 'rebuild of the "ledger"')
    parsed = grounding.parse_cited(item.render())
    assert parsed is not None
    assert parsed.source is SourceKind.PROFILE
    assert parsed.quote == "rebuild of the 'ledger'"
    assert grounding.parse_cited("no citation here") is None


def test_quotes_are_matched_after_folding_only() -> None:
    source = grounding.normalize("Led the rebuild of the merchant settlement ledger in Go — fast.")
    assert grounding.quote_found("rebuild of the MERCHANT  settlement", source)
    assert grounding.quote_found("ledger in Go - fast", source)
    assert not grounding.quote_found("rebuilt the merchant ledger", source)
    assert not grounding.quote_found("Go", source)  # too short to prove anything


def test_finish_drops_ungrounded_and_keeps_grounded() -> None:
    the_job = job(industry="ai", description="You will run Kafka at scale.", work_mode="remote")
    result = finish(raw(), PROFILE, PREFS, the_job, [])
    verdict = result.verdict
    assert verdict.status is MatchStatus.KEPT
    assert len(verdict.reasons) == 2 and len(verdict.gaps) == 1
    assert {why for _, why in result.dropped} == {
        "quote not found in the profile",
        "quote not found in the job",
    }
    assert grounding.check_stored(verdict.reasons, verdict.gaps, PROFILE, PREFS, the_job) == []


def test_a_reason_may_not_cite_the_job_and_a_gap_may_not_cite_the_profile() -> None:
    sources = grounding.Sources.build(PROFILE, PREFS, job(description="Kafka at scale"))
    assert grounding.verify(
        Cited("x", SourceKind.JOB, "Kafka at scale"), sources, grounding.REASON_SOURCES
    )
    assert grounding.verify(
        Cited("x", SourceKind.PROFILE, "building ledgers"), sources, grounding.GAP_SOURCES
    )
    problems = grounding.check_stored(
        ["Plain text with no citation"], [], PROFILE, PREFS, job(description="Kafka")
    )
    assert problems and "no citation" in problems[0]


def test_a_kept_verdict_that_breaks_a_dealbreaker_is_overridden() -> None:
    fintech = job(company={"industry": "fintech"}, description="Kafka at scale")
    result = finish(raw(), PROFILE, PREFS, fintech, [])
    assert result.overridden
    assert result.verdict.status is MatchStatus.RULED_OUT
    assert result.verdict.label is None and result.verdict.appeal is None
    assert result.verdict.ruled_out_reason == 'fintech; you said: "I\'m done with fintech."'
    assert result.broken is PREFS[0]


def test_the_judge_may_rule_out_and_name_the_rule() -> None:
    out = raw(status="ruled_out", label=None, ruled_out_reason="a sales role", broken_rule=1)
    result = finish(out, PROFILE, PREFS, job(industry="ai"), [])
    assert result.verdict.status is MatchStatus.RULED_OUT
    assert result.verdict.ruled_out_reason == "a sales role"
    assert result.broken is PREFS[0]
    preference_only = finish(
        raw(status="ruled_out", label=None, ruled_out_reason="x", broken_rule=2),
        PROFILE,
        PREFS,
        job(industry="ai"),
        [],
    )
    assert preference_only.broken is None  # a preference cannot rule out


def test_unknowns_are_listed_first_in_to_check() -> None:
    result = finish(raw(), PROFILE, PREFS, job(), ["Check: industry not stated"])
    assert result.verdict.to_check == ["Check: industry not stated", "Is there on-call?"]


def test_prompt_and_messages() -> None:
    assert "match judge" in load_prompt()
    messages = build_messages(PROFILE, PREFS, job(industry="ai"), ["Check: x"])
    user = messages[1]["content"]
    assert '1. [DEALBREAKER] industry not_in fintech — "I\'m done with fintech."' in user
    assert "2. [preference, weight 0.8]" in user
    assert "- Check: x" in user
    assert "asha" not in user.lower()  # no contact details reach the model


async def test_judge_pair_makes_one_smart_call(db: AsyncSession) -> None:
    # `db` empties llm_calls afterwards (the gateway writes one row per call).
    llm.fake_llm.on_structured(PURPOSE, lambda messages: raw().model_dump(mode="json"))
    verdict = await judge_pair(PROFILE, PREFS, job(industry="ai", description="Kafka at scale"))
    assert verdict.status is MatchStatus.KEPT
    calls = [r for r in llm.fake_llm.requests if r.purpose == PURPOSE]
    assert len(calls) == 1
    assert calls[0].model == llm.resolve_model("smart")
    assert json.dumps(calls[0].json_schema)  # structured output
    assert PROMPT_VERSION == "judge.v6"


def test_judge_v6_states_the_function_and_strong_fit_principles() -> None:
    """P2-S10: a level or speciality shift is not a different function; strong fit by default."""
    from app.matching.judge import load_prompt

    text = load_prompt()
    assert "A different level or track inside the same function is the same" in text
    assert "A speciality inside the same function is the same function" in text
    assert "A preferred or listed degree field" in text
    assert "Start from `strong_fit`" in text
    assert load_prompt("judge.v5") != text  # v5 is kept unchanged


def _strong() -> JudgeOutput:
    return raw(label="strong_fit")


def test_strong_fit_that_breaks_a_strong_preference_becomes_fit() -> None:
    from app.matching.judge import finish

    wants_health = PreferenceData(
        kind="preference",
        dimension="industry",
        operator="in",
        value=["healthcare"],
        weight=0.6,
        statement="Health products are where I want to stay.",
    )
    the_job = job(industry="ai", description="Kafka at scale")
    stepped = finish(_strong(), PROFILE, [*PREFS, wants_health], the_job, [])
    assert stepped.verdict.label is MatchLabel.FIT
    assert stepped.stepped_down and stepped.unmet is wants_health
    assert stepped.verdict.status is MatchStatus.KEPT  # never changes keep or rule out

    weak = wants_health.model_copy(update={"weight": 0.5})
    kept = finish(_strong(), PROFILE, [*PREFS, weak], the_job, [])
    assert kept.verdict.label is MatchLabel.STRONG_FIT and not kept.stepped_down

    health_job = job(industry="healthcare", description="Kafka at scale")
    met = finish(_strong(), PROFILE, [*PREFS, wants_health], health_job, [])
    assert met.verdict.label is MatchLabel.STRONG_FIT
