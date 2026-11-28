"""The dealbreaker compiler and the in-code check."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from app.contracts import (
    CompanyData,
    Industry,
    JobRecord,
    PreferenceData,
    RoleType,
    Seniority,
    WorkMode,
)
from app.matching import dealbreakers as rules
from app.matching.dealbreakers import Outcome


def rule(dimension: str, operator: str, value: Any, kind: str = "dealbreaker") -> PreferenceData:
    return PreferenceData(
        kind=kind,
        dimension=dimension,
        operator=operator,
        value=value,
        statement=f"{dimension} {operator} {value}",
    )


def job(**fields: Any) -> JobRecord:
    company = fields.pop("company", {})
    now = datetime.now(UTC)
    return JobRecord(
        id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        company=CompanyData(name="Acme", domain="acme.com", **company),
        source="greenhouse",
        title=fields.pop("title", "Engineer"),
        description=fields.pop("description", "A job."),
        content_hash="h",
        first_seen=now,
        last_seen=now,
        **fields,
    )


def test_every_list_dimension_compiles_both_ways() -> None:
    compiled = rules.compile_dealbreakers(
        [
            rule("industry", "not_in", ["fintech", "crypto"]),
            rule("work_mode", "in", ["remote", "hybrid"]),
            rule("role_type", "not_in", ["sales"]),
            rule("company_size", "in", ["51-200"]),
            rule("seniority", "gte", "senior"),
            rule("location", "in", {"countries": ["IN"], "cities": ["Berlin"]}),
            rule("salary", "gte", {"amount": 100, "currency": "USD"}),
            rule("other", "matches", "No on-call"),
        ],
        blocked_domains=["Evil.com"],
    )
    f = compiled.filters
    assert f.exclude_industries == [Industry.FINTECH, Industry.CRYPTO]
    assert f.work_modes == [WorkMode.REMOTE, WorkMode.HYBRID]
    assert f.exclude_role_types == [RoleType.SALES]
    assert f.company_sizes == ["51-200"]
    assert f.seniorities == [
        Seniority.SENIOR,
        Seniority.STAFF,
        Seniority.MANAGER,
        Seniority.DIRECTOR,
        Seniority.EXECUTIVE,
    ]
    assert f.countries == ["IN"] and f.cities == ["Berlin"]
    assert f.salary_min == 100 and f.salary_currency == "USD"
    assert f.exclude_company_domains == ["evil.com"]
    assert f.include_unknown is True
    assert len(compiled.compiled) == 7
    assert [p.dimension for p in compiled.judge_only] == ["other"]
    assert compiled.rejected == []


def test_not_in_and_lte_and_exclusions() -> None:
    f = rules.compile_dealbreakers(
        [
            rule("work_mode", "not_in", ["onsite"]),
            rule("seniority", "lte", "entry"),
            rule("location", "not_in", {"countries": ["US"], "cities": ["Paris"]}),
            rule("company_size", "not_in", ["5001+"]),
            rule("industry", "in", ["ai"]),
            rule("role_type", "in", ["engineering"]),
            rule("salary", "lte", {"amount": 900, "currency": "EUR"}),
        ]
    ).filters
    assert f.exclude_work_modes == [WorkMode.ONSITE]
    assert f.seniorities == [Seniority.INTERN, Seniority.ENTRY]
    assert f.exclude_countries == ["US"] and f.exclude_cities == ["Paris"]
    assert f.exclude_company_sizes == ["5001+"]
    assert f.industries == [Industry.AI] and f.role_types == [RoleType.ENGINEERING]
    assert f.salary_max == 900 and f.salary_currency == "EUR"


def test_rules_on_one_field_must_all_hold() -> None:
    f = rules.compile_dealbreakers(
        [
            rule("work_mode", "in", ["remote", "hybrid"]),
            rule("work_mode", "in", ["hybrid", "onsite"]),
            rule("industry", "not_in", ["fintech"]),
            rule("industry", "not_in", ["gaming"]),
        ]
    ).filters
    assert f.work_modes == [WorkMode.HYBRID]
    assert f.exclude_industries == [Industry.FINTECH, Industry.GAMING]


def test_impossible_and_mixed_currency_rules_are_rejected_with_a_reason() -> None:
    compiled = rules.compile_dealbreakers(
        [
            rule("seniority", "gte", "director"),
            rule("seniority", "lte", "entry"),
            rule("salary", "gte", {"amount": 100, "currency": "USD"}),
            rule("salary", "gte", {"amount": 100, "currency": "EUR"}),
        ]
    )
    reasons = [why for _, why in compiled.rejected]
    assert any("allow no level" in why for why in reasons)
    assert any("two currencies" in why for why in reasons)


def test_preferences_are_not_compiled() -> None:
    compiled = rules.compile_dealbreakers([rule("industry", "not_in", ["ai"], kind="preference")])
    assert compiled.filters.exclude_industries == []
    assert compiled.compiled == []


@pytest.mark.parametrize(
    ("pref", "the_job", "expected"),
    [
        (rule("industry", "not_in", ["fintech"]), job(industry="fintech"), Outcome.BREAKS),
        (
            rule("industry", "not_in", ["fintech"]),
            job(company={"industry": "fintech"}),
            Outcome.BREAKS,
        ),
        (rule("industry", "not_in", ["fintech"]), job(industry="ai"), Outcome.PASSES),
        (rule("industry", "not_in", ["fintech"]), job(), Outcome.UNKNOWN),
        (rule("work_mode", "not_in", ["onsite"]), job(work_mode="onsite"), Outcome.BREAKS),
        (rule("work_mode", "not_in", ["onsite"]), job(), Outcome.UNKNOWN),
        (rule("work_mode", "in", ["remote"]), job(work_mode="hybrid"), Outcome.BREAKS),
        (rule("role_type", "in", ["sales"]), job(role_type="engineering"), Outcome.BREAKS),
        (rule("role_type", "in", ["sales"]), job(role_type="sales"), Outcome.PASSES),
        (rule("company_size", "in", ["51-200"]), job(company={"size": "5001+"}), Outcome.BREAKS),
        (rule("seniority", "gte", "director"), job(seniority="manager"), Outcome.BREAKS),
        (rule("seniority", "gte", "director"), job(seniority="executive"), Outcome.PASSES),
        (rule("seniority", "lte", "entry"), job(seniority="mid"), Outcome.BREAKS),
        (rule("seniority", "not_in", ["intern"]), job(seniority="intern"), Outcome.BREAKS),
        (rule("seniority", "lte", "entry"), job(), Outcome.UNKNOWN),
        (
            rule("location", "in", {"countries": ["GB"]}),
            job(country_codes=["US"], locations=["New York"]),
            Outcome.BREAKS,
        ),
        (
            rule("location", "in", {"countries": ["GB"]}),
            job(country_codes=["GB"], locations=["London"]),
            Outcome.PASSES,
        ),
        (
            rule("location", "in", {"cities": ["Sao Paulo"], "countries": []}),
            job(locations=["São Paulo, Brazil"], country_codes=["BR"]),
            Outcome.PASSES,
        ),
        (
            rule("location", "in", {"cities": ["Pune"]}),
            job(locations=["Bengaluru"], country_codes=["IN"], work_mode="onsite"),
            Outcome.BREAKS,
        ),
        (
            rule("location", "in", {"cities": ["Pune"]}),
            job(locations=["Remote - India"], country_codes=["IN"], work_mode="remote"),
            Outcome.UNKNOWN,
        ),
        (
            rule("location", "in", {"countries": ["SG"]}),
            job(locations=["Remote"], country_codes=["US"], work_mode="remote"),
            Outcome.BREAKS,
        ),
        (rule("location", "in", {"countries": ["SG"]}), job(), Outcome.UNKNOWN),
        (
            rule("location", "not_in", {"countries": ["US"]}),
            job(country_codes=["US"], locations=["NYC"]),
            Outcome.BREAKS,
        ),
        (
            rule("salary", "gte", {"amount": 170000, "currency": "USD"}),
            job(salary_min=120000, salary_max=160000, salary_currency="USD"),
            Outcome.BREAKS,
        ),
        (
            rule("salary", "gte", {"amount": 170000, "currency": "USD"}),
            job(salary_min=150000, salary_max=190000, salary_currency="USD"),
            Outcome.PASSES,
        ),
        (
            rule("salary", "gte", {"amount": 170000, "currency": "USD"}),
            job(salary_min=150000, salary_currency="EUR"),
            Outcome.UNKNOWN,
        ),
        (rule("salary", "gte", {"amount": 170000, "currency": "USD"}), job(), Outcome.UNKNOWN),
        (
            rule("salary", "lte", {"amount": 100, "currency": "USD"}),
            job(salary_min=200, salary_currency="USD"),
            Outcome.BREAKS,
        ),
        (rule("other", "matches", "No on-call"), job(), Outcome.UNKNOWN),
    ],
)
def test_evaluate(pref: PreferenceData, the_job: JobRecord, expected: Outcome) -> None:
    assert rules.evaluate(pref, the_job) is expected


def test_unknown_dealbreakers_become_checks_in_the_persons_words() -> None:
    prefs = [
        rule("work_mode", "not_in", ["onsite"]),
        rule("industry", "not_in", ["fintech"]),
        rule("other", "matches", "No on-call"),
        rule("salary", "gte", {"amount": 1, "currency": "USD"}, kind="preference"),
    ]
    checks = rules.unknown_checks(prefs, job(industry="ai"))
    assert checks == ["Check: work mode not stated; you said: \"work_mode not_in ['onsite']\""]


def test_ruled_out_reason_uses_the_persons_terms() -> None:
    pref = PreferenceData(
        kind="dealbreaker",
        dimension="work_mode",
        operator="not_in",
        value=["onsite"],
        statement="No five days in the office",
    )
    reason = rules.ruled_out_reason(pref, job(work_mode="onsite"))
    assert reason == 'on site; you said: "No five days in the office"'
    fintech = rules.ruled_out_reason(
        rule("industry", "not_in", ["fintech"]), job(company={"industry": "fintech"})
    )
    assert fintech.startswith("fintech;")


def test_breaks_any_ignores_preferences() -> None:
    soft = rule("work_mode", "not_in", ["onsite"], kind="preference")
    hard = rule("industry", "not_in", ["fintech"])
    the_job = job(work_mode="onsite", industry="fintech")
    hit = rules.breaks_any([soft, hard], the_job)
    assert hit is not None and hit[1] is hard
    assert rules.breaks_any([soft], the_job) is None


def test_soft_overlap() -> None:
    prefs = [
        rule("work_mode", "in", ["remote"], kind="preference"),
        rule("industry", "in", ["ai"], kind="preference"),
    ]
    assert rules.soft_overlap(prefs, job(work_mode="remote", industry="ai")) == 1.0
    assert rules.soft_overlap(prefs, job(work_mode="onsite", industry="fintech")) == 0.0
    assert rules.soft_overlap(prefs, job()) == 0.5
    assert rules.soft_overlap([], job()) == 0.5
