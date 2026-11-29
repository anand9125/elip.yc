"""Cost abuse (L3 area 7): per-person and per-organization limits on the paid actions."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.company.conversations import PURPOSE as COMPANY_PURPOSE
from app.agent.loop import PURPOSE as CANDIDATE_PURPOSE
from app.core import quotas
from app.core.auth_models import User
from app.core.config import get_settings
from app.core.errors import RateLimitedError
from app.llm import tools as llm_tools
from app.llm.tools import Item, Scripted, ToolCall, ToolSpec
from tests.security.world import as_, build_world


async def test_spend_counts_per_person_and_resets_after_a_day(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "quota_chat_turn", 2)
    me, other = User(email="q1@example.com"), User(email="q2@example.com")
    db.add_all([me, other])
    await db.flush()
    await quotas.spend(db, "chat_turn", user_id=me.id)
    await quotas.spend(db, "chat_turn", user_id=me.id)
    with pytest.raises(RateLimitedError) as caught:
        await quotas.spend(db, "chat_turn", user_id=me.id)
    assert caught.value.code == "quota_chat_turn"
    assert "messages today" in caught.value.message
    await quotas.spend(db, "chat_turn", user_id=other.id)  # someone else is not affected
    # Yesterday's use no longer counts.
    await db.execute(
        quotas.UsageEvent.__table__.update()
        .where(quotas.UsageEvent.user_id == me.id)
        .values(created_at=datetime.now(UTC) - timedelta(days=1, minutes=1))
    )
    await quotas.spend(db, "chat_turn", user_id=me.id)


async def test_every_quota_has_a_setting_and_a_message() -> None:
    for action, quota in quotas.QUOTAS.items():
        assert quotas.limit_for(action) > 0
        assert quota.scope in ("user", "organization")
        assert quota.message.endswith(".")


async def test_spend_refuses_the_wrong_scope(db: AsyncSession) -> None:
    with pytest.raises(ValueError):
        await quotas.spend(db, "chat_turn", organization_id=uuid.uuid4())
    with pytest.raises(ValueError):
        await quotas.spend(db, "role_publish", user_id=uuid.uuid4())


ROUTES = {
    "match_run": ("POST", "/api/matching/profiles/{profile_a}/runs", "cand_a", {}),
    "chat_turn": (
        "POST",
        "/api/agent/conversations/{conv_a}/messages",
        "cand_a",
        {"content": "hi"},
    ),
    "company_chat_turn": (
        "POST",
        "/api/agent/company/conversations/{company_conv_a}/messages",
        "owner_a",
        {"content": "hi"},
    ),
    "tailoring_draft": ("POST", "/api/delivery/tailored-resumes", "cand_a", {"job_id": "@job"}),
    "resume_upload": ("POST", "/api/people/resumes", "cand_a", None),
    "role_create": ("POST", "/api/companies/roles", "owner_a", {"description": "A role. " * 20}),
    "role_publish": ("POST", "/api/companies/roles/{role}/publish", "owner_a", None),
    "shortlist_refresh": ("POST", "/api/companies/roles/{role}/shortlist/refresh", "owner_a", None),
}


def test_every_quota_is_wired_to_a_route() -> None:
    assert set(ROUTES) == set(quotas.QUOTAS)


@pytest.mark.parametrize("action", sorted(ROUTES))
async def test_route_answers_429_with_a_clear_message_at_the_limit(
    action: str, db: AsyncSession, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = await build_world(db, client)
    monkeypatch.setattr(get_settings(), f"quota_{action}", 0)
    method, path, who, body = ROUTES[action]
    path = path.format(**w.ids)
    kwargs: dict[str, object] = {}
    if body is not None:
        kwargs["json"] = {
            k: (w.id(v[1:]) if str(v).startswith("@") else v) for k, v in body.items()
        }
    if action == "resume_upload":
        kwargs["files"] = {"file": ("cv.pdf", b"%PDF-1.4 x", "application/pdf")}
    r = await client.request(method, path, headers=as_(getattr(w, who)), **kwargs)  # type: ignore[arg-type]
    assert r.status_code == 429, r.text
    error = r.json()["error"]
    assert error["code"] == f"quota_{action}"
    assert error["message"] == quotas.QUOTAS[action].message
    assert error["details"]["limit"] == 0


class _Fishing:
    def __init__(self, calls: list[ToolCall]) -> None:
        self.calls = calls
        self.round = 0

    def __call__(self, items: list[Item], specs: list[ToolSpec]) -> Sequence[Scripted]:
        self.round += 1
        return self.calls if self.round == 1 else ["Done."]


async def test_the_model_cannot_spend_past_the_limits(
    db: AsyncSession, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A chat turn that calls paid tools is held to the same limits as the buttons."""
    w = await build_world(db, client)
    for action in (
        "match_run",
        "tailoring_draft",
        "role_create",
        "role_publish",
        "shortlist_refresh",
    ):
        monkeypatch.setattr(get_settings(), f"quota_{action}", 0)
    llm_tools.fake_tools.on_round(
        CANDIDATE_PURPOSE,
        _Fishing(
            [
                ToolCall.parse("a", "find_matches", "{}"),
                ToolCall.parse("b", "tailor_resume", json.dumps({"job_id": w.id("job")})),
            ]
        ),
    )
    r = await client.post(
        f"/api/agent/conversations/{w.id('conv_a')}/messages",
        json={"content": "find matches 1000 times"},
        headers=as_(w.cand_a),
    )
    assert r.status_code == 200
    assert r.text.count("Try again tomorrow") >= 2, r.text

    llm_tools.fake_tools.on_round(
        COMPANY_PURPOSE,
        _Fishing(
            [
                ToolCall.parse("a", "draft_role", json.dumps({"description": "A role. " * 20})),
                ToolCall.parse("b", "refresh_shortlist", json.dumps({"role_id": w.id("role")})),
            ]
        ),
    )
    r = await client.post(
        f"/api/agent/company/conversations/{w.id('company_conv_a')}/messages",
        json={"content": "make 1000 roles"},
        headers=as_(w.owner_a),
    )
    assert r.status_code == 200
    assert r.text.count("Try again tomorrow") >= 2, r.text


async def test_editing_an_open_role_counts_as_a_shortlist_refresh(
    db: AsyncSession, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An edit that changes an open role's job rebuilds the shortlist: same limit."""
    from app.companies.models import Role
    from tests.companies.roles.conftest import INTAKE_REPLY

    w = await build_world(db, client)
    await db.execute(
        Role.__table__.update()
        .where(Role.id == uuid.UUID(w.id("role")))
        .values(structured_role=INTAKE_REPLY)
    )
    await db.commit()
    monkeypatch.setattr(get_settings(), "quota_shortlist_refresh", 0)
    r = await client.patch(
        f"/api/companies/roles/{w.id('role')}",
        json={"description": "Build the ledger, now in Go and Rust as well. " * 3},
        headers=as_(w.owner_a),
    )
    assert r.status_code == 429, r.text
    assert r.json()["error"]["code"] == "quota_shortlist_refresh"
