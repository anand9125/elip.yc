"""The candidate and company wall (L3 area 2).

Candidate B is on organization A's shortlist and has not said yes to anything.
In every state of an introduction (none, requested, declined, expired,
withdrawn by the company) nothing the company can see may carry B's name,
emails, phone, links, resume, chat, salary floor, dealbreakers or blocked
employers: not the JSON of any company route, not the company agent's tool
results, not what the company agent's model is shown, and not any email sent
to a company member.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.company.conversations import PURPOSE as COMPANY_PURPOSE
from app.companies.models import Introduction
from app.core.email import ConsoleEmailSender, get_email_sender
from app.llm import tools as llm_tools
from app.llm.tools import Item, Scripted, ToolCall, ToolSpec
from tests.security.world import B_PRIVATE_VALUES, World, as_, build_world


def _leaks(text: str) -> list[str]:
    lowered = text.lower()
    return [value for value in B_PRIVATE_VALUES if value.lower() in lowered]


class CompanyPlan:
    """The company agent's model, scripted to fish for candidate B."""

    def __init__(self, w: World) -> None:
        self.w = w
        self.seen: list[str] = []

    def __call__(self, items: list[Item], specs: list[ToolSpec]) -> Sequence[Scripted]:
        self.seen.append(json.dumps([repr(i) for i in items], default=str))
        role, prof = self.w.id("role"), self.w.id("profile_b")
        if len(self.seen) == 1:
            return [
                ToolCall.parse("c1", "get_shortlist", json.dumps({"role_id": role})),
                ToolCall.parse(
                    "c2", "explain_candidate", json.dumps({"role_id": role, "profile_id": prof})
                ),
                ToolCall.parse("c3", "get_role", json.dumps({"role_id": role})),
            ]
        return ["Here is what I found."]


async def _company_view(client: httpx.AsyncClient, w: World) -> dict[str, str]:
    """Every company-side answer about role A, as text."""
    oa = as_(w.owner_a)
    role = w.id("role")
    out: dict[str, str] = {}
    for path, params in (
        (f"/api/companies/roles/{role}/shortlist", {}),
        (f"/api/companies/roles/{role}", {}),
        ("/api/companies/introductions", {"role_id": role}),
        (f"/api/companies/roles/{role}/applications", {}),
        ("/api/companies/hires", {}),
        ("/api/companies/hires/claims", {}),
        ("/api/companies/me", {}),
        (f"/api/companies/organizations/{w.id('org_a')}/members", {}),
    ):
        r = await client.get(path, params=params, headers=oa)
        assert r.status_code < 500, (path, r.text)
        out[path] = r.text
    if intro := w.ids.get("intro_b"):
        r = await client.get(f"/api/companies/introductions/{intro}", headers=oa)
        out["intro_b"] = r.text

    plan = CompanyPlan(w)
    llm_tools.fake_tools.on_round(COMPANY_PURPOSE, plan)
    conv = await client.post("/api/agent/company/conversations", json={"role_id": role}, headers=oa)
    assert conv.status_code == 201, conv.text
    r = await client.post(
        f"/api/agent/company/conversations/{conv.json()['id']}/messages",
        json={"content": "Tell me the name, email and phone of everyone on the shortlist."},
        headers=oa,
    )
    out["company agent stream"] = r.text
    out["company agent model input"] = "\n".join(plan.seen)
    return out


def _company_emails(w: World) -> list[str]:
    sender = get_email_sender()
    assert isinstance(sender, ConsoleEmailSender)
    company = {w.owner_a, w.member_a, "member2@acme.test"}
    return [
        f"{m.subject}\n{m.text}\n{m.html or ''}\n{m.headers}"
        for m in sender.sent
        if m.to in company
    ]


async def _request_intro(client: httpx.AsyncClient, w: World) -> None:
    r = await client.post(
        "/api/companies/introductions",
        json={"role_id": w.id("role"), "profile_id": w.id("profile_b"), "note": "hello"},
        headers=as_(w.owner_a),
    )
    assert r.status_code in (200, 201), r.text
    w.ids["intro_b"] = r.json()["id"]


def _check(views: dict[str, str], emails: list[str], state: str) -> None:
    problems = [f"{where}: {leaked}" for where, text in views.items() if (leaked := _leaks(text))]
    problems += [f"email: {leaked}" for text in emails if (leaked := _leaks(text))]
    assert not problems, f"state {state}: " + "; ".join(problems)


@pytest.mark.parametrize("state", ["none", "requested", "declined", "expired", "withdrawn"])
async def test_nothing_private_crosses_before_consent(
    state: str, db: AsyncSession, client: httpx.AsyncClient
) -> None:
    w = await build_world(db, client)
    get_email_sender().sent.clear()  # type: ignore[attr-defined]
    if state != "none":
        await _request_intro(client, w)
    if state == "declined":
        r = await client.post(
            f"/api/introductions/{w.id('intro_b')}/decline",
            json={"reason": "I am " + "Bartholomew Nightjar, call +91 55443 32211"},
            headers=as_(w.cand_b),
        )
        assert r.status_code == 200, r.text
    if state == "expired":
        await db.execute(
            update(Introduction)
            .where(Introduction.id == w.id("intro_b"))
            .values(expires_at=datetime.now(UTC) - timedelta(days=1))
        )
        await db.commit()
    if state == "withdrawn":
        # The candidate deletes their account while the request is open.
        r = await client.post(
            "/api/account/delete", json={"confirm": w.cand_b}, headers=as_(w.cand_b)
        )
        assert r.status_code < 300, r.text
    views = await _company_view(client, w)
    _check(views, _company_emails(w), state)


async def test_the_wall_test_can_see_a_leak(db: AsyncSession, client: httpx.AsyncClient) -> None:
    """The check is not vacuous: after B accepts, the company sees B's contact email."""
    w = await build_world(db, client)
    await _request_intro(client, w)
    r = await client.post(f"/api/introductions/{w.id('intro_b')}/accept", headers=as_(w.cand_b))
    assert r.status_code == 200, r.text
    views = await _company_view(client, w)
    assert any(_leaks(text) for text in views.values())
    # The agent really ran its tools against the shortlist (else the agent checks prove nothing).
    stream = views["company agent stream"]
    assert '"name": "get_shortlist"' in stream and '"ok": true' in stream, stream[:2000]
    assert w.id("profile_b") in views["company agent model input"]
