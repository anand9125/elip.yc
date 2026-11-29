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


# --- P2-S8: "Remoto" and postings in another language (C.4) --------------------------

PT_TEXT = (
    "Sobre a Neon. Queremos ser, cada vez mais, um time excepcional que constrói e apoia "
    "equipes diversas. Você vai trabalhar com dados de crédito para uma das maiores "
    "fintechs do Brasil, com autonomia e com o nosso time de produto. Nós somos uma "
    "empresa que não para de crescer e os nossos clientes são o centro de tudo que "
    "fazemos para que a vida financeira seja mais simples para todos."
)
EN_TEXT = (
    "About the role. You will work with our data team to build the models that power our "
    "credit products. We are looking for someone who loves to ship, and you will own the "
    "pipeline end to end. Our team is remote and we work across time zones with the "
    "rest of the company, and your work will reach millions of customers."
)
OLIVER = _profile("London, United Kingdom", "GB")
LENA = _profile("Berlin, Germany", "DE")
BEATRIZ = _profile("São Paulo, Brazil", "BR")


@pytest.mark.parametrize(
    ("person", "job", "expected"),
    [
        # The two Neon cases from P1-S8: "Remoto" in Portuguese is not "hires anywhere".
        (OLIVER, _job(["Remoto"], [], WorkMode.REMOTE, description=PT_TEXT), reach.Reach.NO),
        (LENA, _job(["Remoto"], [], WorkMode.REMOTE, description=PT_TEXT), reach.Reach.NO),
        # Someone in Brazil can take it.
        (BEATRIZ, _job(["Remoto"], [], WorkMode.REMOTE, description=PT_TEXT), reach.Reach.UNCLEAR),
        # "Remoto" alone, text too short to tell the language: still local.
        (OLIVER, _job(["Remoto"], [], None), reach.Reach.NO),
        # An English remote posting with no countries stays "check where it hires".
        (OLIVER, _job(["Remote"], [], WorkMode.REMOTE, description=EN_TEXT), reach.Reach.UNCLEAR),
        # A German posting for someone in Germany is fine.
        (
            LENA,
            _job(
                ["Remote"],
                [],
                WorkMode.REMOTE,
                description="Wir suchen dich für unser Team. Du arbeitest mit der Gruppe und "
                "wir sind für dich da. Das ist eine Rolle mit Verantwortung, die nicht "
                "langweilig ist, und wir freuen uns auf die Bewerbung mit deinem Lebenslauf "
                "für die Stelle und das Team, das mit dir wächst und die Kunden betreut.",
            ),
            reach.Reach.UNCLEAR,
        ),
    ],
)
def test_remote_in_another_language_is_local(
    person: ProfileData, job: JobData, expected: reach.Reach
) -> None:
    assert reach.check_pair(person, [], job).reach is expected


def test_posting_language() -> None:
    assert reach.posting_language(_job([], [], None, description=PT_TEXT)) == "pt"
    assert reach.posting_language(_job([], [], None, description=EN_TEXT)) == "en"
    assert reach.posting_language(_job([], [], None, description="Short.")) is None


# --- P2-S8: a function the person said they do not want (C.3) -------------------------

KABIR_RULE = PreferenceData(
    kind=PreferenceKind.PREFERENCE,
    dimension=PreferenceDimension.ROLE_TYPE,
    operator=PreferenceOperator.IN,
    value=["engineering"],
    weight=0.8,
    statement="I want to keep leading engineering teams, not move into operations.",
)
KABIR = _profile("Noida, India", "IN")


def test_excluded_functions_reads_the_persons_words() -> None:
    from app.matching import dealbreakers as rules

    assert set(rules.excluded_functions([KABIR_RULE])) == {"operations"}
    soft = KABIR_RULE.model_copy(update={"statement": "Hands on ML engineering or research."})
    assert rules.excluded_functions([soft]) == {}
    no_sales = KABIR_RULE.model_copy(
        update={"operator": PreferenceOperator.NOT_IN, "value": ["sales"], "statement": "No sales"}
    )
    assert set(rules.excluded_functions([no_sales])) == {"sales"}


def test_a_kept_stretch_in_an_unwanted_function_is_ruled_out() -> None:
    from app.contracts import RoleType

    paytm = _job(
        ["Noida, Uttar Pradesh"],
        ["IN"],
        WorkMode.ONSITE,
        title="Program Manager - Global Expansion",
        role_type=RoleType.OPERATIONS,
    )
    raw = _raw_kept().model_copy(update={"label": MatchLabel.STRETCH})
    result = finish(raw, KABIR, [KABIR_RULE], paytm, [])
    assert result.verdict.status is MatchStatus.RULED_OUT and result.overridden
    assert "an operations role" in (result.verdict.ruled_out_reason or "")
    eng = paytm.model_copy(update={"role_type": RoleType.ENGINEERING})
    assert finish(raw, KABIR, [KABIR_RULE], eng, []).verdict.status is MatchStatus.KEPT


def test_excluded_functions_fire_only_on_what_was_ruled_out() -> None:
    """P2-S10: the ban ends with its clause, and "not only" bans nothing."""
    from app.matching import dealbreakers as rules

    def said(statement: str) -> set[str]:
        return set(
            rules.excluded_functions([KABIR_RULE.model_copy(update={"statement": statement})])
        )

    assert said("Not operations, but I would enjoy sales or marketing work.") == {"operations"}
    assert said("Not only engineering; product management is fine too.") == set()
    assert said("I want to stay in customer success.") == set()
    assert said("I only want engineering work, not support or sales.") == {
        "customer_success",
        "sales",
    }
    # Wanting a track is a preference, not a ban on the other track.
    assert said("I want to keep leading engineering teams as a manager.") == set()


# ------------------------------------------------------------- B47 (L2)

PRIYA = _profile("Mumbai, India", "IN")
BITGO = _job(["India"], ["IN"], WorkMode.ONSITE, company="BitGo", title="Product Designer – India")


@pytest.mark.parametrize(
    ("job", "expected", "reason"),
    [
        (BITGO, reach.Reach.NO, "on site, but the posting does not say which city"),
        (
            _job(["India"], ["IN"], WorkMode.HYBRID),
            reach.Reach.NO,
            "hybrid, but the posting does not say which city",
        ),
        (_job(["APAC"], ["IN"], WorkMode.ONSITE), reach.Reach.NO, None),
        (_job(["Mumbai, India"], ["IN"], WorkMode.ONSITE), reach.Reach.YES, None),
        (_job(["Bombay"], ["IN"], WorkMode.HYBRID), reach.Reach.YES, None),
        (_job(["India"], ["IN"], WorkMode.REMOTE), reach.Reach.YES, None),
        (_job(["Remote - India"], ["IN"], WorkMode.ONSITE), reach.Reach.UNCLEAR, None),
        (_job(["India"], ["IN"], None), reach.Reach.UNCLEAR, None),
    ],
)
def test_on_site_with_no_city_is_set_aside_for_a_person_with_a_home_city(
    job: JobData, expected: reach.Reach, reason: str | None
) -> None:
    result = reach.check_pair(PRIYA, [], job)
    assert result.reach is expected
    if reason:
        assert result.reason == reason


def test_country_only_on_site_is_kept_for_someone_without_a_city_or_who_relocates() -> None:
    country_only = _profile("India", "IN")
    assert reach.check_pair(country_only, [], BITGO).reach is reach.Reach.UNCLEAR
    moves = PreferenceData(
        kind=PreferenceKind.PREFERENCE,
        dimension=PreferenceDimension.OTHER,
        operator=PreferenceOperator.MATCHES,
        value="would relocate",
        statement="I'd relocate for the right role.",
    )
    assert reach.check_pair(PRIYA, [moves], BITGO).reach is reach.Reach.YES


def test_judge_cannot_keep_the_bitgo_case() -> None:
    result = finish(_raw_kept(), PRIYA, [], BITGO, [])
    assert result.verdict.status is MatchStatus.RULED_OUT and result.overridden
    assert result.verdict.ruled_out_reason == "on site, but the posting does not say which city"


def test_the_rerank_prefers_the_persons_own_function() -> None:
    from app.contracts import RoleType
    from app.matching import rerank

    sneha = ProfileData.model_validate(
        {
            "contact": {"full_name": "S"},
            "headline": "Frontend engineer building learning products",
            "current_title": "Frontend Engineer",
            "location": "Pune, India",
            "country": "IN",
        }
    )
    assert rerank.person_functions(sneha, []) == {RoleType.ENGINEERING}
    assert rerank.function_of_title("Engineering Manager") is RoleType.ENGINEERING
    assert rerank.function_of_title("Senior Product Designer") is RoleType.DESIGN
    assert rerank.function_of_title("Head of Fulfillment Operations") is RoleType.OPERATIONS

    def record(role: RoleType) -> JobRecord:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
        return JobRecord(
            id=uuid.uuid4(),
            company_id=uuid.uuid4(),
            company=CompanyData(name="Acme"),
            source="greenhouse",
            title="Customer Success Specialist",
            description="Help schools use our product.",
            locations=["Pune, India"],
            country_codes=["IN"],
            work_mode=WorkMode.HYBRID,
            role_type=role,
            content_hash="h",
            first_seen=now,
            last_seen=now,
        )

    same = rerank.score_job(
        similarity=0.5, profile=sneha, preferences=[], job=record(RoleType.ENGINEERING)
    )
    other = rerank.score_job(
        similarity=0.5, profile=sneha, preferences=[], job=record(RoleType.CUSTOMER_SUCCESS)
    )
    assert same.parts["function"] == 1.0 and other.parts["function"] == 0.0
    assert same.score > other.score

    wants_design = PreferenceData(
        kind=PreferenceKind.PREFERENCE,
        dimension=PreferenceDimension.ROLE_TYPE,
        operator=PreferenceOperator.IN,
        value=["design"],
        statement="Design roles.",
    )
    assert rerank.person_functions(sneha, [wants_design]) == {RoleType.DESIGN}
