"""Fixtures for the company agent: the roles fixtures, a fake explain reply, and a scripted
fake model that picks tools from keywords and reads ids out of earlier tool results."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from typing import Any

import httpx
import pytest

from app import llm
from app.agent import events
from app.agent.company.conversations import PURPOSE
from app.companies.explain import build
from app.companies.explain.fake import fake_reply
from app.llm import tools as llm_tools
from app.llm.tools import Item, Scripted, ToolCall, ToolSpec
from tests.companies.roles.conftest import BACKEND_ROLE, fake_replies, org, seeded

__all__ = ["fake_replies", "org", "seeded"]

API = "/api/agent/company"


@pytest.fixture(autouse=True)
def _reset_tools() -> Iterator[None]:
    llm_tools.fake_tools.reset()
    llm_tools.set_tool_provider(None)
    llm.fake_llm.on_structured(build.PURPOSE, fake_reply)
    yield
    llm_tools.fake_tools.reset()
    llm_tools.set_tool_provider(None)


def call(name: str, n: int = 1, **arguments: Any) -> ToolCall:
    return ToolCall.parse(f"call_{name}_{n}", name, json.dumps(arguments, default=str))


def _results(items: list[Item]) -> list[dict[str, Any]]:
    return [json.loads(str(i.get("output"))) for i in items if i.get("type") == "tool_result"]


def _last_user(items: list[Item]) -> str:
    for item in reversed(items):
        if item.get("role") == "user":
            return str(item.get("content", ""))
    return ""


def first_person(items: list[Item]) -> str | None:
    for out in reversed(_results(items)):
        people = (out.get("result") or {}).get("people")
        if people:
            return str(people[0]["profile_id"])
    return None


class Script:
    """One tool per keyword; after a tool result, a reply that echoes it."""

    def __init__(self) -> None:
        self.seen: list[list[Item]] = []
        self.extra: dict[str, Any] = {}

    def __call__(self, items: list[Item], specs: list[ToolSpec]) -> Sequence[Scripted]:
        self.seen.append(items)
        text = _last_user(items).lower()
        this_turn = items[max(i for i, it in enumerate(items) if it.get("role") == "user") :]
        done = _results(this_turn)
        if done:
            last = done[-1]
            if not last["ok"]:
                return [f"That did not work: {last['error']}"]
            if "draft" in text and "publish" in text and len(done) == 1:
                return [call("publish_role", 2)]
            return [f"Done: {json.dumps(last['result'], default=str)[:200]}"]
        person = first_person(items) or self.extra.get("profile_id")
        role = self.extra.get("role_id")
        rid = {"role_id": role} if role else {}
        if text.startswith("draft"):
            return [call("draft_role", description=BACKEND_ROLE)]
        if "publish" in text:
            return [call("publish_role", **rid)]
        if "update" in text:
            return [call("update_role", title="Staff Backend Engineer", seniority="staff", **rid)]
        if "list roles" in text:
            return [call("list_roles")]
        if "show the role" in text:
            return [call("get_role", **rid)]
        if "refresh" in text:
            return [call("refresh_shortlist", **rid)]
        if "shortlist" in text:
            return [call("get_shortlist", **rid)]
        if "why" in text:
            return [call("explain_candidate", profile_id=person, **rid)]
        if "not a fit" in text or "interested in them" in text:
            verdict = "not_a_fit" if "not a fit" in text else "interested"
            return [call("give_shortlist_feedback", profile_id=person, verdict=verdict,
                         reason="Strong ledger work", **rid)]  # fmt: skip
        if "introduc" in text and "list" in text:
            return [call("list_introductions", **rid)]
        if "introduc" in text:
            return [call("request_introduction", profile_id=person, note="We'd love to talk.",
                         **rid)]  # fmt: skip
        return ["What will this person own?"]

    def install(self) -> Script:
        llm_tools.fake_tools.on_round(PURPOSE, self)
        return self


@pytest.fixture
def script() -> Script:
    return Script().install()


async def new_conversation(
    client: httpx.AsyncClient, headers: dict[str, str], **body: Any
) -> httpx.Response:
    return await client.post(f"{API}/conversations", headers=headers, json=body or None)


async def say(
    client: httpx.AsyncClient, headers: dict[str, str], conversation_id: str, text: str
) -> tuple[httpx.Response, list[dict[str, Any]]]:
    response = await client.post(
        f"{API}/conversations/{conversation_id}/messages", headers=headers, json={"content": text}
    )
    return response, events.decode(response.text) if response.status_code == 200 else []


def result(evs: list[dict[str, Any]], name: str) -> dict[str, Any]:
    found = [e for e in evs if e["type"] == "tool_result" and e["name"] == name]
    assert found, f"no {name} result in {[e['type'] + ':' + e.get('name', '') for e in evs]}"
    return found[-1]
