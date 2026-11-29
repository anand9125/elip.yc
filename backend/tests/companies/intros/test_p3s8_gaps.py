"""P3-S8: the gaps the Phase 3 reports left open."""

from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies import service as companies_service
from app.companies.models import Introduction, Role, Shortlist
from app.contracts import ProfileVisibility
from app.core import audit
from app.core.audit_models import AuditLog
from app.core.email import ConsoleEmailSender
from app.core.fake_company import company_round, read_role
from app.llm import tools as llm_tools
from app.people import service as people_service
from tests.companies.intros.conftest import World, as_, make_world

BASE = "/api/companies/introductions"


async def _request(client: httpx.AsyncClient, w: World, i: int) -> httpx.Response:
    return await client.post(
        BASE,
        json={"role_id": str(w.role_id), "profile_id": str(w.people[i].profile_id)},
        headers=as_(w.member_email),
    )


async def test_a_queued_refresh_does_not_hide_the_finished_shortlist(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    db.add(Shortlist(role_id=w.role_id, entries=[], status="queued"))
    db.add(Shortlist(role_id=w.role_id, entries=[], status="running"))
    await db.commit()
    got = await _request(client, w, 0)
    assert got.status_code == 201, got.text


async def test_company_introductions_across_roles(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    other = Role(organization_id=w.org_id, title="SRE", raw_description="x", status="open")
    db.add(other)
    await db.flush()
    db.add(Shortlist(role_id=other.id, entries=[w.people[1].match_id], status="done"))
    await db.commit()
    assert (await _request(client, w, 0)).status_code == 201
    second = await client.post(
        BASE,
        json={"role_id": str(other.id), "profile_id": str(w.people[1].profile_id)},
        headers=as_(w.member_email),
    )
    assert second.status_code == 201
    # Another organization's introductions are never listed.
    x = await make_world(db, name="Beta", domain="beta.com", people=1)
    await db.commit()
    await client.post(
        BASE,
        json={"role_id": str(x.role_id), "profile_id": str(x.people[0].profile_id)},
        headers=as_(x.member_email),
    )
    every = await client.get(BASE, headers=as_(w.member_email))
    assert every.status_code == 200
    assert {i["role_id"] for i in every.json()} == {str(w.role_id), str(other.id)}
    one = await client.get(BASE, params={"role_id": str(other.id)}, headers=as_(w.member_email))
    assert [i["role_id"] for i in one.json()] == [str(other.id)]


async def test_hiding_or_blocking_withdraws_open_requests_now(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    x = await make_world(db, name="Beta", domain="beta.com", people=0)
    db.add(Shortlist(role_id=x.role_id, entries=[w.people[1].match_id], status="done"))
    await db.commit()
    assert (await _request(client, w, 0)).status_code == 201
    assert (await _request(client, w, 1)).status_code == 201
    beta = await client.post(
        BASE,
        json={"role_id": str(x.role_id), "profile_id": str(w.people[1].profile_id)},
        headers=as_(x.member_email),
    )
    assert beta.status_code == 201, beta.text

    await people_service.set_visibility(db, w.people[0].profile_id, ProfileVisibility.HIDDEN)
    await people_service.add_block(db, w.people[1].profile_id, "acme.com")
    rows = {
        (r.profile_id, r.role_id): r
        for r in await db.scalars(select(Introduction).execution_options(populate_existing=True))
    }
    hidden = rows[(w.people[0].profile_id, w.role_id)]
    assert hidden.status == "expired" and hidden.withdrawn_reason == "hidden"
    blocked = rows[(w.people[1].profile_id, w.role_id)]
    assert blocked.withdrawn_at is not None
    # The block names Acme only: Beta's request stays open.
    assert rows[(w.people[1].profile_id, x.role_id)].status == "requested"


async def test_people_who_declined_stay_off_the_shortlist(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    w = await make_world(db)
    await db.commit()
    intro = (await _request(client, w, 0)).json()
    no = await client.post(
        f"/api/introductions/{intro['id']}/decline", json={}, headers=as_(w.people[0].email)
    )
    assert no.status_code == 200, no.text
    excluded = await companies_service.excluded_profile_ids_for_role(db, w.role_id)
    assert excluded == {w.people[0].profile_id}
    await db.commit()
    got = await client.get(
        f"/api/companies/roles/{w.role_id}/shortlist", headers=as_(w.member_email)
    )
    assert got.status_code == 200, got.text
    shown = {e["profile"]["id"] for e in got.json()["entries"]}
    assert str(w.people[0].profile_id) not in shown
    assert str(w.people[1].profile_id) in shown


async def test_core_audit_record_writes_a_plain_row(db: AsyncSession) -> None:
    eid = uuid.uuid4()
    await audit.record(
        db, action="test.done", entity_type="things", entity_id=eid, after={"id": eid}
    )
    row = await db.scalar(select(AuditLog).where(AuditLog.entity_id == eid))
    assert row is not None and row.after == {"id": str(eid)} and row.actor_id is None


def test_every_module_writes_audit_through_core() -> None:
    """No module builds its own ``audit_log`` table construct any more."""
    from pathlib import Path

    app = Path(__file__).resolve().parents[3] / "app"
    offenders = [
        str(p.relative_to(app))
        for p in app.rglob("*.py")
        if 'table(\n    "audit_log"' in p.read_text() or 'table("audit_log"' in p.read_text()
    ]
    assert offenders == []


async def test_primary_resume_file_is_none_without_a_resume(db: AsyncSession) -> None:
    w = await make_world(db, people=1)
    assert await people_service.get_primary_resume_file(db, w.people[0].profile_id) is None


async def test_invitation_link_points_at_the_web_page(
    db: AsyncSession, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sender = ConsoleEmailSender(default_sender="orgs@test.local")
    monkeypatch.setattr("app.companies.orgs.service.get_email_sender", lambda: sender)
    w = await make_world(db, people=0)
    await db.commit()
    got = await client.post(
        f"/api/companies/organizations/{w.org_id}/invitations",
        json={"email": "ravi@acme.com"},
        headers=as_(w.member_email),
    )
    assert got.status_code == 202, got.text
    [mail] = sender.sent
    assert "/company/join?token=" in mail.text and "/companies/join" not in mail.text


def test_fake_intake_reads_the_role() -> None:
    got = read_role(
        "Senior Backend Engineer in Bengaluru, hybrid. Python, PostgreSQL and Kafka. "
        "Pay 40 to 55 lakh."
    )
    assert got["title"] == "Senior Backend Engineer"
    assert got["seniority"] == "senior" and got["work_mode"] == "hybrid"
    assert got["locations"] == ["Bengaluru"] and got["country_codes"] == ["IN"]
    assert got["skills"] == ["Python", "PostgreSQL", "Kafka"]
    assert (got["salary_min"], got["salary_max"], got["salary_currency"]) == (
        4_000_000,
        5_500_000,
        "INR",
    )


def test_fake_company_turn_interviews_then_drafts() -> None:
    items: list[llm_tools.Item] = [llm_tools.text_item("system", "x")]
    items.append(llm_tools.text_item("user", "I need a senior backend engineer."))
    [first] = company_round(items, [])
    assert isinstance(first, str) and first.endswith("?")
    for n in range(4):
        items.append(llm_tools.text_item("assistant", "q"))
        items.append(llm_tools.text_item("user", f"answer {n}"))
    [call] = company_round(items, [])
    assert isinstance(call, llm_tools.ToolCall) and call.name == "draft_role"
    items.append(llm_tools.text_item("user", "Looks good, publish it."))
    [call] = company_round(items, [])
    assert isinstance(call, llm_tools.ToolCall) and call.name == "publish_role"
