"""Shareable wants: every dimension and operator, and what is never shared (B43)."""

from __future__ import annotations

from typing import Any

import pytest

from app.companies.explain.wants import satisfied, shareable_wants
from app.companies.roles.schemas import RoleFields
from app.contracts import PreferenceData

SECRET = "my manager at Practo was awful"


def pref(dimension: str, operator: str, value: Any, kind: str = "preference") -> PreferenceData:
    return PreferenceData.model_validate(
        {
            "kind": kind,
            "dimension": dimension,
            "operator": operator,
            "value": value,
            "weight": 0.5,
            "statement": f"{SECRET} and I want this (statement for {dimension})",
        }
    )


SHARED = [
    (pref("role_type", "in", ["design"]), "wants design work"),
    (pref("work_mode", "in", ["hybrid", "remote"]), "open to hybrid or remote work"),
    (pref("seniority", "in", ["senior", "staff"]), "aiming for senior or staff roles"),
    (pref("seniority", "gte", "staff"), "aiming for staff level or above"),
    (
        pref("location", "in", {"cities": ["Bengaluru"], "countries": ["IN"]}),
        "open to working in Bengaluru or IN",
    ),
    (pref("industry", "in", ["healthcare"]), "interested in healthcare"),
    (
        pref("industry", "in", ["developer_tools", "ai", "saas"]),
        "interested in developer tools, ai or saas",
    ),
    # A dealbreaker that says what they want is shared as a plain want, not as a rule.
    (pref("work_mode", "in", ["remote"], kind="dealbreaker"), "open to remote work"),
]

NEVER = [
    pref("salary", "gte", {"amount": 4500000, "currency": "INR"}),
    pref("salary", "lte", {"amount": 9000000, "currency": "INR"}),
    pref("other", "matches", "Wants to leave because of a bad manager"),
    pref("company_size", "in", ["51-200"]),
    pref("industry", "not_in", ["fintech", "crypto"], kind="dealbreaker"),
    pref("work_mode", "not_in", ["onsite"], kind="dealbreaker"),
    pref("role_type", "not_in", ["sales"]),
    pref("seniority", "not_in", ["manager"]),
    pref("seniority", "lte", "senior"),
    pref("location", "not_in", {"cities": ["Lagos"]}, kind="dealbreaker"),
]


@pytest.mark.parametrize(("preference", "text"), SHARED)
def test_each_shareable_dimension_becomes_a_plain_fact(
    preference: PreferenceData, text: str
) -> None:
    wants = shareable_wants([preference])
    assert [w.text for w in wants] == [text]
    assert wants[0].id == "w1"
    assert SECRET not in wants[0].text and "statement" not in wants[0].text
    assert "dealbreaker" not in wants[0].text


@pytest.mark.parametrize(
    "preference", NEVER, ids=lambda p: f"{p.dimension.value}-{p.operator.value}"
)
def test_never_shared(preference: PreferenceData) -> None:
    assert shareable_wants([preference]) == []


def test_mixed_list_keeps_only_shareable_and_never_the_words() -> None:
    wants = shareable_wants([p for p, _ in SHARED] + NEVER)
    texts = " ".join(w.text for w in wants)
    for forbidden in ("4500000", "45", "fintech", "Lagos", "manager", "51-200", SECRET, "onsite"):
        assert forbidden not in texts
    assert [w.id for w in wants] == [f"w{i}" for i in range(1, len(wants) + 1)]
    # The same sentence from two rows is one want.
    assert len({w.text for w in wants}) == len(wants)


def test_satisfied_compares_structured_fields_only() -> None:
    fields = RoleFields(
        title="Senior Backend Engineer",
        seniority="senior",
        work_mode="hybrid",
        locations=["Bengaluru, India"],
        country_codes=["IN"],
        role_type="engineering",
        industry="healthcare",
    )
    wants = shareable_wants(
        [
            pref("work_mode", "in", ["hybrid", "remote"]),
            pref("seniority", "gte", "senior"),
            pref("role_type", "in", ["engineering"]),
            pref("industry", "in", ["healthcare"]),
            pref("location", "in", {"cities": ["Bengaluru"]}),
            pref("role_type", "in", ["design"]),
        ]
    )
    lines = {w.dimension + ":" + w.text: satisfied(w, fields) for w in wants}
    assert sum(1 for v in lines.values() if v) == 5
    assert lines["role_type:wants design work"] is None
    assert satisfied(wants[0], RoleFields()) is None
