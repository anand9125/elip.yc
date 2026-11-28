"""B25 in code (reach), the judge's location override, and the list a person sees."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.contracts import (
    CompanyData,
    JobData,
    JobRecord,
    LocationValue,
    MatchLabel,
    MatchStatus,
    PreferenceData,
    PreferenceDimension,
    PreferenceKind,
    PreferenceOperator,
    ProfileData,
    WorkMode,
)
from app.matching import funnel, reach
from app.matching.judge import JudgeOutput, finish


def _profile(location: str, country: str) -> ProfileData:
    return ProfileData.model_validate(
        {
            "contact": {"full_name": "A Person"},
            "headline": "Backend engineer",
            "location": location,
            "country": country,
        }
    )


def _job(locations: list[str], codes: list[str], mode: WorkMode | None, **extra: Any) -> JobData:
    return JobData(
        company=CompanyData(name=extra.pop("company", "Acme")),
        source="greenhouse",
        title=extra.pop("title", "Backend Engineer"),
        description=extra.pop("description", "Build services."),
        locations=locations,
        country_codes=codes,
        work_mode=mode,
        **extra,
    )


ASHA = _profile("Bengaluru, India", "IN")


@pytest.mark.parametrize(
    ("job", "expected"),
    [
        (_job(["Bangalore, India"], ["IN"], WorkMode.HYBRID), reach.Reach.YES),
        (_job(["Bengaluru"], ["IN"], None), reach.Reach.YES),
        (_job(["Pune, India"], ["IN"], WorkMode.HYBRID), reach.Reach.NO),
        (_job(["Pune, India"], ["IN"], None), reach.Reach.UNLIKELY),
        (_job(["Helsinki", "Berlin"], ["FI", "DE"], None), reach.Reach.NO),
        (_job(["London"], ["GB"], WorkMode.ONSITE), reach.Reach.NO),
        (_job(["Remote"], [], WorkMode.REMOTE), reach.Reach.UNCLEAR),
        (_job(["Remote - India"], ["IN"], WorkMode.REMOTE), reach.Reach.YES),
        (_job(["Remote - EMEA"], ["GB", "DE"], WorkMode.REMOTE), reach.Reach.NO),
        (_job(["India"], ["IN"], None), reach.Reach.UNCLEAR),
        (_job(["Remote - EMEA"], [], WorkMode.REMOTE), reach.Reach.NO),
        (_job(["Remote", "APAC"], [], WorkMode.REMOTE), reach.Reach.UNCLEAR),
        (_job(["Pune", "Bengaluru"], ["IN"], WorkMode.HYBRID), reach.Reach.YES),
    ],
)
def test_reach_table(job: JobData, expected: reach.Reach) -> None:
    assert reach.check_pair(ASHA, [], job).reach is expected


def test_location_rules_widen_where_a_person_can_work() -> None:
    lena = _profile("Berlin, Germany", "DE")
    germany = PreferenceData(
        kind=PreferenceKind.PREFERENCE,
        dimension=PreferenceDimension.LOCATION,
        operator=PreferenceOperator.IN,
        value=LocationValue(countries=["DE"], cities=["Berlin"]),
        statement="Berlin, elsewhere in Germany is okay.",
    )
    munich = _job(["Munich"], ["DE"], WorkMode.HYBRID)
    assert reach.check_pair(lena, [], munich).reach is reach.Reach.NO
    assert reach.check_pair(lena, [germany], munich).reach is reach.Reach.YES


def test_reach_filters_limit_retrieval_to_the_country() -> None:
    from app.contracts import JobSearchFilters

    place = reach.place_of(ASHA, [])
    assert funnel.reach_filters(JobSearchFilters(), place).countries == ["IN"]


def _raw_kept() -> JudgeOutput:
    return JudgeOutput(
        status=MatchStatus.KEPT,
        label=MatchLabel.FIT,
        headline_reason="Good backend role.",
        reasons=[],
        gaps=[],
        to_check=[],
        appeal="x",
        ruled_out_reason=None,
        broken_rule=None,
    )


def test_judge_cannot_keep_a_job_the_person_cannot_work_from() -> None:
    wolt = _job(["Helsinki", "Berlin"], ["FI", "DE"], None, company="Wolt")
    result = finish(_raw_kept(), ASHA, [], wolt, [])
    assert result.verdict.status is MatchStatus.RULED_OUT and result.overridden
    assert "Helsinki" in (result.verdict.ruled_out_reason or "")


def test_judge_asks_where_a_remote_job_hires() -> None:
    remote = _job(["Remote"], [], WorkMode.REMOTE)
    result = finish(_raw_kept(), ASHA, [], remote, [])
    assert result.verdict.status is MatchStatus.KEPT
    assert any("remote" in line.lower() for line in result.verdict.to_check)


def _cand(company: str, title: str, score: float) -> funnel._Candidate:
    job = JobRecord.model_validate(
        {
            **_job(
                ["Bengaluru"], ["IN"], WorkMode.HYBRID, company=company, title=title
            ).model_dump(),
            "id": uuid.uuid4(),
            "company_id": uuid.uuid5(uuid.NAMESPACE_DNS, company),
            "content_hash": "h",
            "first_seen": "2026-11-01T00:00:00Z",
            "last_seen": "2026-11-01T00:00:00Z",
        }
    )
    return funnel._Candidate(
        profile_id=uuid.uuid4(), profile=ASHA, preferences=[], job=job, score=score
    )


def test_diversify_collapses_reposts_and_caps_a_company() -> None:
    ranked = [
        _cand("Okta", "Senior Software Engineer (Bengaluru)", 0.9),
        _cand("Okta", "Senior Software Engineer - Remote", 0.89),
        _cand("Okta", "Staff Software Engineer", 0.88),
        _cand("Okta", "Senior SRE", 0.87),
        _cand("Okta", "Senior Software Engineer II", 0.86),
        _cand("GitLab", "Senior Backend Engineer", 0.5),
    ]
    chosen, collapsed, capped = funnel.diversify(ranked, 30)
    names = [c.job.company.name for c in chosen]
    assert collapsed == 1 and capped == 1
    assert names.count("Okta") == funnel.RERANK_PER_COMPANY and "GitLab" in names
