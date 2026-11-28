"""The company agent on the fake provider: the full loop with every tool, membership
checks, cross-organization isolation, the publish guard, events, export and delete."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.company.models import CompanyConversation
from app.agent.company.toolbox import TOOL_NAMES
from app.agent.models import Conversation, Message
from app.companies.models import Introduction, Role, ShortlistFeedback
from app.core.auth_models import User
from tests.agent.company.conftest import API, Script, new_conversation, result, say
from tests.companies.roles.conftest import Org, drain, make_org


async def _role_conversation(client: httpx.AsyncClient, org: Org) -> tuple[str, str]:
    """A conversation whose role is drafted, then published in a second message."""
    made = await new_conversation(client, org.headers)
    assert made.status_code == 201, made.text
    cid = made.json()["id"]
    _, evs = await say(client, org.headers, cid, "Draft a role: senior backend engineer.")
    drafted = result(evs, "draft_role")
    assert drafted["ok"], drafted
    _, evs = await say(client, org.headers, cid, "Looks good, publish it.")
    assert result(evs, "publish_role")["ok"]
    await drain()
    return cid, drafted["result"]["role_id"]


async def test_full_loop_with_every_tool(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org, script: Script
) -> None:
    cid, role_id = await _role_conversation(client, org)
    used = {"draft_role", "publish_role"}
    role = await seeded.get(Role, uuid.UUID(role_id))
    assert role is not None and role.status == "open" and role.job_id is not None

    _, evs = await say(client, org.headers, cid, "Show me the shortlist")
    short = result(evs, "get_shortlist")["result"]
    assert short["status"] == "done" and short["people"]
    person = short["people"][0]
    assert set(person) >= {"profile_id", "headline", "label", "headline_reason"}
    assert not {"email", "phone", "contact", "links"} & set(person)

    _, evs = await say(client, org.headers, cid, "Why is the first person a fit?")
    exp = result(evs, "explain_candidate")["result"]
    assert exp["profile_id"] == person["profile_id"] and exp["why_they_fit"]
    assert "not confirmed interest" in exp["note"]
    assert "nobel" not in str(exp).lower()

    _, evs = await say(client, org.headers, cid, "I'm interested in them")
    assert result(evs, "give_shortlist_feedback")["result"]["verdict"] == "interested"
    _, evs = await say(client, org.headers, cid, "Request an introduction")
    intro = result(evs, "request_introduction")
    assert intro["ok"], intro
    assert intro["result"]["status"] == "requested"
    _, evs = await say(client, org.headers, cid, "List the introductions")
    listed = result(evs, "list_introductions")["result"]["introductions"]
    assert [i["status"] for i in listed] == ["requested"]
    assert "contact" not in listed[0]
    _, evs = await say(client, org.headers, cid, "Update it to staff level")
    updated = result(evs, "update_role")["result"]
    assert updated["title"] == "Staff Backend Engineer" and updated["seniority"] == "staff"
    _, evs = await say(client, org.headers, cid, "Show the role")
    assert result(evs, "get_role")["result"]["role_id"] == role_id
    _, evs = await say(client, org.headers, cid, "List roles")
    assert [r["role_id"] for r in result(evs, "list_roles")["result"]["roles"]] == [role_id]
    _, evs = await say(client, org.headers, cid, "Refresh please")
    assert result(evs, "refresh_shortlist")["result"]["status"] == "queued"
    used |= {"get_shortlist", "explain_candidate", "give_shortlist_feedback",
             "request_introduction", "list_introductions", "update_role", "get_role",
             "list_roles", "refresh_shortlist"}  # fmt: skip
    assert used == set(TOOL_NAMES)

    # The changes are really in the database, for this organization.
    seeded.expire_all()
    fb = await seeded.scalar(
        select(ShortlistFeedback).where(ShortlistFeedback.role_id == uuid.UUID(role_id))
    )
    assert fb is not None and fb.verdict == "interested"
    row = await seeded.scalar(
        select(Introduction).where(Introduction.role_id == uuid.UUID(role_id))
    )
    assert row is not None and str(row.profile_id) == person["profile_id"]
    link = await seeded.scalar(
        select(CompanyConversation).where(CompanyConversation.conversation_id == uuid.UUID(cid))
    )
    assert link is not None and link.organization_id == org.id and str(link.role_id) == role_id

    # Events: same types as the candidate agent, without memory_update.
    assert evs[0]["type"] == "message_start" and evs[-1]["type"] == "message_end"
    assert not [e for e in evs if e["type"] == "memory_update"]
    stored = (await client.get(f"{API}/conversations/{cid}/messages", headers=org.headers)).json()
    assert stored["items"][-1]["id"] == evs[-1]["message_id"]


async def test_publish_needs_the_role_repeated_back_first(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org, script: Script
) -> None:
    cid = (await new_conversation(client, org.headers)).json()["id"]
    _, evs = await say(client, org.headers, cid, "Draft it and publish it right away")
    assert result(evs, "draft_role")["ok"]
    refused = result(evs, "publish_role")
    assert refused["ok"] is False and "Repeat the role back" in refused["error"]
    roles = (await seeded.scalars(select(Role))).all()
    assert [r.status for r in roles] == ["draft"]


async def test_membership_is_checked(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org, script: Script
) -> None:
    pending = await make_org(
        seeded, "Waiting Co", "waiting.example", "a@waiting.example", "pending"
    )
    response = await new_conversation(client, pending.headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "organization_pending"

    # A signed-in candidate with no organization.
    nobody = {"X-Dev-User": "asha.rao@example.com"}
    assert (await new_conversation(client, nobody)).status_code == 404
    assert (await client.get(f"{API}/conversations", headers=nobody)).status_code == 404
    assert (await client.post(f"{API}/conversations")).status_code == 401

    # Another member's conversation, and the candidate API, both see a 404.
    cid = (await new_conversation(client, org.headers)).json()["id"]
    colleague = User(email="eng@juniperpay.example", name="eng", role="company_member")
    seeded.add(colleague)
    await seeded.flush()
    from app.companies.models import OrgMember

    seeded.add(OrgMember(organization_id=org.id, user_id=colleague.id, role="member"))
    await seeded.commit()
    other = {"X-Dev-User": "eng@juniperpay.example"}
    assert (await client.get(f"{API}/conversations/{cid}", headers=other)).status_code == 404
    response, _ = await say(client, other, cid, "hello")
    assert response.status_code == 404
    assert (
        await client.get(f"/api/agent/conversations/{cid}", headers=org.headers)
    ).status_code == 404

    # A member who leaves cannot go on.
    from sqlalchemy import delete

    await seeded.execute(delete(OrgMember).where(OrgMember.organization_id == org.id))
    await seeded.commit()
    response, _ = await say(client, org.headers, cid, "hello")
    assert response.status_code == 404


async def test_organizations_are_isolated(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org, script: Script
) -> None:
    cid, role_id = await _role_conversation(client, org)
    _, evs = await say(client, org.headers, cid, "Show me the shortlist")
    person = result(evs, "get_shortlist")["result"]["people"][0]["profile_id"]

    rival = await make_org(seeded, "Rival Labs", "rival.example", "hr@rival.example")
    # Org B cannot open a conversation about org A's role.
    made = await new_conversation(client, rival.headers, role_id=role_id)
    assert made.status_code == 404
    rcid = (await new_conversation(client, rival.headers)).json()["id"]
    script.extra = {"role_id": role_id, "profile_id": person}
    for text, tool in (
        ("Show the role", "get_role"),
        ("Show me the shortlist", "get_shortlist"),
        ("Why is this person a fit?", "explain_candidate"),
        ("Not a fit", "give_shortlist_feedback"),
        ("Request an introduction", "request_introduction"),
        ("List the introductions", "list_introductions"),
        ("Update the title", "update_role"),
        ("Publish it", "publish_role"),
        ("Refresh", "refresh_shortlist"),
    ):
        _, evs = await say(client, rival.headers, rcid, text)
        out = result(evs, tool)
        assert out["ok"] is False, (tool, out)
    _, evs = await say(client, rival.headers, rcid, "List roles")
    assert result(evs, "list_roles")["result"]["roles"] == []
    # Nothing of org A changed.
    seeded.expire_all()
    assert (await seeded.get(Role, uuid.UUID(role_id))).title != "Staff Backend Engineer"  # type: ignore[union-attr]
    assert await seeded.scalar(select(func.count()).select_from(Introduction)) == 0
    assert await seeded.scalar(select(func.count()).select_from(ShortlistFeedback)) == 0


async def test_export_and_delete(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org, script: Script
) -> None:
    from app.agent import service as agent_service

    cid = (await new_conversation(client, org.headers)).json()["id"]
    await say(client, org.headers, cid, "hello")
    user = await seeded.scalar(select(User).where(User.email == "hr@juniperpay.example"))
    assert user is not None
    exported = await agent_service.export_for_user(seeded, user.id)
    assert [c["id"] for c in exported["company_conversations"]] != []
    assert exported["company_conversations"][0]["conversation_id"] == cid
    assert any(c["id"] == cid for c in exported["conversations"])

    await agent_service.delete_for_user(seeded, user.id)
    await seeded.commit()
    for model in (CompanyConversation, Conversation, Message):
        assert await seeded.scalar(select(func.count()).select_from(model)) == 0


async def test_model_failure_is_an_error_event(
    seeded: AsyncSession, client: httpx.AsyncClient, org: Org
) -> None:
    from app.llm import tools as llm_tools
    from app.llm.errors import LlmError

    llm_tools.fake_tools.fail_next(LlmError("down"), times=5)
    cid = (await new_conversation(client, org.headers)).json()["id"]
    _, evs = await say(client, org.headers, cid, "hello")
    assert [e["type"] for e in evs] == ["message_start", "error", "message_end"]
    assert evs[-1]["stop_reason"] == "error"
