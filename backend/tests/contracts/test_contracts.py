from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from app.contracts import (
    SENIORITY_RANK,
    CompanyData,
    CompanyProfileView,
    ContactData,
    ExperienceData,
    FunnelCounts,
    JobData,
    JobRecord,
    JobSearchFilters,
    JudgeVerdict,
    LocationValue,
    MatchData,
    MatchRunResult,
    PreferenceData,
    ProfileData,
    ProfileRecord,
    SalaryValue,
    Seniority,
    SkillData,
    content_hash,
    job_embedding_text,
    profile_embedding_text,
)


def _job(**overrides: object) -> JobData:
    base: dict[str, object] = {
        "company": CompanyData(name="Acme", domain="acme.test", industry="fintech"),
        "source": "greenhouse",
        "board_token": "acme",
        "external_id": "123",
        "title": "Senior Backend Engineer",
        "description": "Build payment APIs in Python and Postgres.",
        "locations": ["Bengaluru, India"],
        "country_codes": ["IN"],
        "work_mode": "hybrid",
        "seniority": "senior",
        "role_type": "engineering",
        "skills": ["Python", "PostgreSQL"],
        "summary": "Own the payments API.",
    }
    base.update(overrides)
    return JobData.model_validate(base)


# --- preferences ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("dimension", "operator", "value"),
    [
        ("industry", "not_in", ["fintech", "crypto"]),
        ("work_mode", "in", ["remote", "hybrid"]),
        ("role_type", "not_in", ["sales"]),
        ("company_size", "in", ["11-50", "51-200"]),
        ("seniority", "in", ["senior", "staff"]),
        ("seniority", "gte", "senior"),
        ("location", "in", {"countries": ["IN"], "cities": ["Bengaluru"]}),
        ("location", "not_in", {"cities": ["Gurugram"]}),
        ("salary", "gte", {"amount": 4_000_000, "currency": "INR"}),
        ("other", "matches", "No on-call rotations"),
    ],
)
def test_valid_preferences(dimension: str, operator: str, value: object) -> None:
    pref = PreferenceData.model_validate(
        {"kind": "dealbreaker", "dimension": dimension, "operator": operator, "value": value,
         "statement": "in my own words"}
    )  # fmt: skip
    assert pref.weight == 1.0
    again = PreferenceData.model_validate(pref.model_dump(mode="json"))
    assert again == pref  # survives a JSON round trip, as it must to be stored


@pytest.mark.parametrize(
    ("dimension", "operator", "value"),
    [
        ("industry", "not_in", ["finance-ish"]),  # not in the vocabulary
        ("industry", "not_in", []),  # empty list
        ("industry", "gte", "fintech"),  # ranges only for seniority and salary
        ("work_mode", "in", "remote"),  # must be a list
        ("seniority", "gte", ["senior"]),  # must be one value
        ("seniority", "gte", "wizard"),
        ("location", "in", ["IN"]),  # must be a LocationValue
        ("location", "in", {"countries": [], "cities": []}),
        ("location", "in", {"countries": ["India"]}),  # not an ISO code
        ("salary", "in", {"amount": 10, "currency": "USD"}),
        ("salary", "gte", {"amount": 0, "currency": "USD"}),
        ("salary", "gte", {"amount": 10, "currency": "dollars"}),
        ("other", "in", "free text"),
        ("industry", "matches", "fintech"),
    ],
)
def test_invalid_preferences(dimension: str, operator: str, value: object) -> None:
    with pytest.raises(ValidationError):
        PreferenceData.model_validate(
            {"kind": "preference", "dimension": dimension, "operator": operator, "value": value,
             "weight": 0.5, "statement": "x"}
        )  # fmt: skip


def test_preference_value_types() -> None:
    location = PreferenceData.model_validate(
        {"kind": "preference", "dimension": "location", "operator": "in",
         "value": {"cities": ["Pune"]}, "weight": 0.4, "statement": "Pune ideally"}
    )  # fmt: skip
    salary = PreferenceData.model_validate(
        {"kind": "dealbreaker", "dimension": "salary", "operator": "gte",
         "value": {"amount": 120000, "currency": "USD"}, "statement": "120k minimum"}
    )  # fmt: skip
    assert isinstance(location.value, LocationValue)
    assert isinstance(salary.value, SalaryValue)


def test_preference_weight_and_statement_rules() -> None:
    base = {"kind": "preference", "dimension": "work_mode", "operator": "in", "value": ["remote"]}
    with pytest.raises(ValidationError):
        PreferenceData.model_validate({**base, "weight": 1.5, "statement": "remote"})
    with pytest.raises(ValidationError):
        PreferenceData.model_validate({**base, "weight": 0.5, "statement": ""})
    with pytest.raises(ValidationError):
        PreferenceData.model_validate({**base, "statement": "remote", "mood": "hopeful"})


# --- judge verdict and matches -------------------------------------------------


def test_kept_verdict_needs_a_label() -> None:
    with pytest.raises(ValidationError, match="needs a label"):
        JudgeVerdict(status="kept", headline_reason="Strong Python background")
    verdict = JudgeVerdict(status="kept", label="fit", headline_reason="Strong Python background")
    assert verdict.reasons == [] and verdict.gaps == [] and verdict.to_check == []


def test_ruled_out_verdict_needs_a_reason() -> None:
    with pytest.raises(ValidationError, match="ruled_out_reason"):
        JudgeVerdict(status="ruled_out", headline_reason="Fintech")
    verdict = JudgeVerdict(
        status="ruled_out", headline_reason="Fintech", ruled_out_reason="You said no fintech."
    )
    assert verdict.label is None


def test_match_data_extends_the_verdict() -> None:
    verdict = JudgeVerdict(
        status="kept", label="strong_fit", headline_reason="h", reasons=["r"], gaps=["g"],
        to_check=["salary not listed"], appeal="Ownership of a new product line",
    )  # fmt: skip
    match = MatchData(
        profile_id=uuid.uuid4(), job_id=uuid.uuid4(), score=0.91, **verdict.model_dump()
    )
    assert match.label == "strong_fit"
    assert match.ruled_out_by is None
    with pytest.raises(ValidationError):
        MatchData(profile_id=uuid.uuid4(), job_id=uuid.uuid4(), status="kept", headline_reason="h")


def test_match_run_result_defaults() -> None:
    result = MatchRunResult(
        run_id=uuid.uuid4(), subject_kind="profile", subject_id=uuid.uuid4(), trigger="on_demand"
    )
    assert result.counts == FunnelCounts()
    assert result.skipped is False and result.matches == [] and result.cost_usd == 0.0


# --- jobs and profiles -----------------------------------------------------------


def test_job_data_rules() -> None:
    job = _job()
    assert job.origin == "public"
    with pytest.raises(ValidationError):
        _job(country_codes=["India"])
    with pytest.raises(ValidationError):
        _job(work_mode="in_space")
    with pytest.raises(ValidationError):
        _job(salary_currency="rupees")
    with pytest.raises(ValidationError):
        _job(company={"name": "Acme", "industry": "money"})


def test_job_record_is_open_until_closed() -> None:
    now = datetime.now(UTC)
    record = JobRecord(
        **_job().model_dump(), id=uuid.uuid4(), company_id=uuid.uuid4(), content_hash="h",
        first_seen=now, last_seen=now,
    )  # fmt: skip
    assert record.is_open
    assert not record.model_copy(update={"closed_at": now}).is_open


def test_job_search_filters_default_to_open_jobs() -> None:
    filters = JobSearchFilters()
    assert filters.open_only is True and filters.include_unknown is True
    assert filters.model_dump(exclude_defaults=True) == {}
    with pytest.raises(ValidationError):
        JobSearchFilters(countries=["in"])


def test_seniority_ladder_is_ordered() -> None:
    assert SENIORITY_RANK[Seniority.INTERN] < SENIORITY_RANK[Seniority.MID]
    assert SENIORITY_RANK[Seniority.SENIOR] < SENIORITY_RANK[Seniority.STAFF]
    assert SENIORITY_RANK[Seniority.DIRECTOR] < SENIORITY_RANK[Seniority.EXECUTIVE]


def _profile() -> ProfileData:
    return ProfileData(
        contact=ContactData(
            full_name="Asha Rao", email="asha@example.test", phone="+91 90000 00000"
        ),
        headline="Backend engineer, payments",
        summary="Six years building payment systems.",
        years_experience=6,
        seniority="senior",
        location="Bengaluru, India",
        country="IN",
        experiences=[
            ExperienceData(
                company="PayCo",
                title="Senior Engineer",
                start_date=date(2021, 3, 1),
                is_current=True,
                bullets=["Cut settlement latency by 40%"],
            )
        ],
        skills=[SkillData(name="Python", years=6), SkillData(name="PostgreSQL")],
    )


def test_company_view_has_no_contact_details() -> None:
    assert "contact" not in CompanyProfileView.model_fields
    record = ProfileRecord(
        **_profile().model_dump(), id=uuid.uuid4(), user_id=uuid.uuid4(), visibility="visible",
        created_at=datetime.now(UTC), updated_at=datetime.now(UTC),
    )  # fmt: skip
    view = CompanyProfileView.model_validate(
        record.model_dump(include=set(CompanyProfileView.model_fields))
    )
    dumped = view.model_dump_json()
    assert "asha@example.test" not in dumped and "90000" not in dumped and "Asha Rao" not in dumped
    assert view.headline == "Backend engineer, payments"


# --- the texts we embed ----------------------------------------------------------


def test_job_embedding_text_is_compact_and_has_the_signal() -> None:
    text = job_embedding_text(_job(description="x" * 50_000))
    assert text.startswith("Senior Backend Engineer at Acme")
    assert "Python, PostgreSQL" in text and "Bengaluru" in text and "Own the payments API." in text
    assert "xxxx" not in text  # the summary is used, not the long description
    assert len(text) < 2000


def test_job_embedding_text_falls_back_to_the_description() -> None:
    text = job_embedding_text(_job(summary=None, description="Build payment APIs. " * 500))
    assert "Build payment APIs." in text and len(text) < 2000


def test_profile_embedding_text_leaves_out_contact_details() -> None:
    text = profile_embedding_text(_profile())
    assert "Backend engineer, payments" in text and "Python" in text and "PayCo" in text
    assert "asha@example.test" not in text and "Asha Rao" not in text and "90000" not in text


def test_content_hash_is_stable_and_separates_parts() -> None:
    assert content_hash("a", "b") == content_hash("a", "b")
    assert content_hash("a", "b") != content_hash("ab", "")
    assert content_hash("a", None) == content_hash("a", "")
    assert len(content_hash("x")) == 64
