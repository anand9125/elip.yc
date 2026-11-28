"""Company explanations: grounding in code, built with the shortlist, cached and rebuilt,
used by the shortlist read, exported and deleted."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.companies.explain import build
from app.companies.explain.fake import fake_reply
from app.companies.explain.models import CompanyExplanationRow
from app.companies.explain.schemas import ExplainDraft
from app.companies.explain.wants import shareable_wants
from app.companies.roles.schemas import RoleFields
from app.contracts import CompanyProfileView, PreferenceData, ProfileVisibility
from app.llm.models import LlmCall
from app.people import service as people_service
from tests.companies.roles.conftest import BACKEND_ROLE, Org

BASE = "/api/companies/roles"

VIEW = CompanyProfileView.model_validate(
    {
        "id": str(uuid.uuid4()),
        "headline": "Senior backend engineer, payments infrastructure",
        "current_title": "Senior Software Engineer",
        "current_company": "Northwind Payments",
        "location": "Bengaluru, India",
        "years_experience": 8,
        "experiences": [
            {
                "company": "Northwind Payments",
                "title": "Senior Software Engineer",
                "is_current": True,
                "bullets": ["Led the rebuild of the merchant settlement ledger in Go."],
            }
        ],
        "skills": [{"name": "Python"}, {"name": "Go"}, {"name": "PostgreSQL"}],
    }
)
FIELDS = RoleFields(
    title="Senior Backend Engineer", seniority="senior", work_mode="hybrid",
    locations=["Bengaluru, India"], country_codes=["IN"], skills=["Go", "Kafka"],
)  # fmt: skip
PREFS = [
    PreferenceData.model_validate(p)
    for p in (
        {"kind": "preference", "dimension": "work_mode", "operator": "in",
         "value": ["hybrid", "remote"], "statement": "Hybrid or remote is ideal for me."},
        {"kind": "preference", "dimension": "salary", "operator": "gte",
         "value": {"amount": 4500000, "currency": "INR"}, "statement": "At least 45 lakhs."},
        {"kind": "dealbreaker", "dimension": "industry", "operator": "not_in",
         "value": ["fintech"], "statement": "I'm done with fintech."},
    )
]  # fmt: skip


def _ground(draft: dict[str, Any]) -> Any:
    role_text = build.render_role(FIELDS, BACKEND_ROLE)
    return build.ground(
        ExplainDraft.model_validate(draft),
        role_text=role_text,
        person_text=build.render_person(VIEW),
        wants=shareable_wants(PREFS),
        fields=FIELDS,
        prompt_version="company_explain.v1",
    )


def test_inputs_never_carry_private_preferences() -> None:
    messages = build.build_messages(
        build.render_role(FIELDS, BACKEND_ROLE), build.render_person(VIEW), shareable_wants(PREFS)
    )
    text = "\n".join(str(m["content"]) for m in messages)
    for private in ("45 lakhs", "4500000", "done with fintech", "Hybrid or remote is ideal"):
        assert private not in text
    assert "w1: open to hybrid or remote work" in text


def test_grounding_keeps_cited_lines_and_drops_the_rest() -> None:
    out = _ground(
        {
            "headline": "Rebuilt a settlement ledger in Go.",
            "reasons": [
                {
                    "claim": "Has rebuilt a ledger in Go.",
                    "quote": "rebuild of the merchant settlement ledger",
                },
                {"claim": "Won a Nobel prize.", "quote": "won a Nobel prize in 2019"},
                {"claim": "Has 12 years in Go.", "quote": "Go"},  # number not in the view
                {"claim": "Email them at a@b.com", "quote": "Senior Software Engineer"},
                {"claim": "Is very interested in this role.", "quote": "Senior Software Engineer"},
            ],
            "to_check": [
                {"claim": "Kafka is not on their profile.", "quote": "PostgreSQL and Kafka"},
                {"claim": "Check something.", "quote": "not in the role at all"},
            ],
            "appeal": [
                {"claim": "The role is hybrid, which suits them.", "want_id": "w1"},
                {"claim": "Pay clears their salary floor.", "want_id": "w1"},
                {"claim": "Invented want.", "want_id": "w9"},
            ],
        }
    )
    assert [r.text for r in out.reasons] == ["Has rebuilt a ledger in Go."]
    assert [c.text for c in out.to_check] == ["Kafka is not on their profile."]
    assert [(a.text, a.source) for a in out.appeal] == [
        ("The role is hybrid, which suits them.", "model")
    ]
    assert out.headline == "Rebuilt a settlement ledger in Go."
    assert out.dropped == 7  # four reasons, one check, two appeal lines
    assert out.wants == ["open to hybrid or remote work"]


def test_code_adds_appeal_when_the_role_meets_a_want() -> None:
    out = _ground({"headline": "x" * 500, "reasons": [], "to_check": [], "appeal": []})
    assert out.headline == build.FALLBACK_HEADLINE
    assert [(a.source, a.want) for a in out.appeal] == [("code", "open to hybrid or remote work")]
    assert "hybrid" in out.appeal[0].text


# --- in the database ---------------------------------------------------------------


@pytest.fixture(autouse=True)
def _explain_reply() -> None:
    llm.fake_llm.on_structured(build.PURPOSE, fake_reply)


async def _publish(client: httpx.AsyncClient, org: Org) -> dict[str, Any]:
    from tests.companies.roles.conftest import drain

    made = await client.post(BASE, json={"description": BACKEND_ROLE}, headers=org.headers)
    role = made.json()
    await client.post(f"{BASE}/{role['id']}/publish", headers=org.headers)
    await drain()
    return role


async def _calls(session: AsyncSession) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(LlmCall).where(LlmCall.purpose == build.PURPOSE)
        )
        or 0
    )


async def test_shortlist_build_writes_explanations_the_read_uses(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    role = await _publish(client, org)
    rows = (await seeded.scalars(select(CompanyExplanationRow))).all()
    assert rows, "the shortlist task wrote no explanations"
    built = await _calls(seeded)
    assert built == len(rows)

    body = (await client.get(f"{BASE}/{role['id']}/shortlist", headers=org.headers)).json()
    assert body["entries"]
    for entry in body["entries"]:
        exp = entry["explanation"]
        assert exp["version"] == 1 and exp["headline"]
        assert entry["headline_reason"] == exp["headline"]
        assert entry["reasons"] == [r["text"] for r in exp["reasons"]]
        assert entry["gaps"] == []  # the judge's text is never read (B43)
        text = str(entry).lower()
        assert "nobel" not in text and "45 lakh" not in text and "salary" not in text
    assert any(e["appeal"] for e in body["entries"])
    # Reading again costs nothing: the stored explanations are current.
    await client.get(f"{BASE}/{role['id']}/shortlist", headers=org.headers)
    assert await _calls(seeded) == built


async def test_a_change_on_either_side_rebuilds(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    role = await _publish(client, org)
    body = (await client.get(f"{BASE}/{role['id']}/shortlist", headers=org.headers)).json()
    person = uuid.UUID(body["entries"][0]["profile"]["id"])
    row = await seeded.scalar(
        select(CompanyExplanationRow).where(CompanyExplanationRow.profile_id == person)
    )
    assert row is not None
    row_id, old_person, old_role = row.id, row.person_version, row.role_hash

    # The person adds a shareable want: their version changes, the role's does not.
    profile = await people_service.get_profile(seeded, person)
    await people_service.create_preference(
        seeded, profile.id,
        PreferenceData.model_validate({
            "kind": "preference", "dimension": "industry", "operator": "in",
            "value": ["healthcare"], "statement": "Healthcare would be great.",
        }),
    )  # fmt: skip
    await seeded.commit()
    before = await _calls(seeded)
    await client.get(f"{BASE}/{role['id']}/shortlist", headers=org.headers)
    assert await _calls(seeded) == before + 1
    seeded.expire_all()
    row = await seeded.get(CompanyExplanationRow, row_id)
    assert row is not None and row.person_version != old_person and row.role_hash == old_role
    assert "interested in healthcare" in row.explanation["wants"]

    # The role changes: rebuilt in the refresh it triggers.
    current = (await client.get(f"{BASE}/{role['id']}", headers=org.headers)).json()["fields"]
    fields = {**current, "skills": ["Rust"]}
    await client.patch(f"{BASE}/{role['id']}", json={"fields": fields}, headers=org.headers)
    from tests.companies.roles.conftest import drain

    await drain()
    seeded.expire_all()
    row = await seeded.get(CompanyExplanationRow, row_id)
    assert row is not None and row.role_hash != old_role


async def test_hidden_person_gets_no_explanation_and_delete_removes_them(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    from app.companies import service as companies_service
    from app.companies.explain import service as explain_service
    from app.companies.models import Role

    role = await _publish(client, org)
    body = (await client.get(f"{BASE}/{role['id']}/shortlist", headers=org.headers)).json()
    person = uuid.UUID(body["entries"][0]["profile"]["id"])
    profile = await people_service.get_profile(seeded, person)

    exported = await companies_service.export_for_user(seeded, profile.user_id)
    assert len(exported["company_explanations"]) == 1

    await people_service.set_visibility(seeded, person, ProfileVisibility.HIDDEN)
    await seeded.commit()
    row = await seeded.get(Role, uuid.UUID(role["id"]))
    assert row is not None
    assert await explain_service.explanation_for(seeded, row, person) is None

    await companies_service.delete_for_user(seeded, profile.user_id)
    await seeded.commit()
    left = await seeded.scalar(
        select(func.count())
        .select_from(CompanyExplanationRow)
        .where(CompanyExplanationRow.profile_id == person)
    )
    assert left == 0
