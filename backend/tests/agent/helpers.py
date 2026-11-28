from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from app.agent import events
from app.agent.loop import PURPOSE
from app.llm import tools as llm_tools
from app.llm.tools import Item, Scripted, ToolCall, ToolSpec

ALICE = {"X-Dev-User": "alice@example.com"}
BOB = {"X-Dev-User": "bob@example.com"}
API = "/api/agent"


def call(name: str, call_id: str | None = None, **arguments: Any) -> ToolCall:
    return ToolCall.parse(call_id or f"call_{name}", name, json.dumps(arguments))


class Plan:
    """Scripted rounds for the fake model: round n returns ``rounds[n]``."""

    def __init__(self, *rounds: Sequence[Scripted]) -> None:
        self.rounds = list(rounds)
        self.seen: list[list[Item]] = []
        self.offered: list[list[str]] = []

    def __call__(self, items: list[Item], specs: list[ToolSpec]) -> Sequence[Scripted]:
        self.seen.append(items)
        self.offered.append([s.name for s in specs])
        n = len(self.seen) - 1
        return self.rounds[n] if n < len(self.rounds) else ["(no more script)"]

    def install(self) -> Plan:
        llm_tools.fake_tools.on_round(PURPOSE, self)
        return self


async def new_conversation(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    response = await client.post(f"{API}/conversations", headers=headers)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def post(
    client: httpx.AsyncClient, headers: dict[str, str], conversation_id: str, text: str
) -> tuple[httpx.Response, list[dict[str, Any]]]:
    response = await client.post(
        f"{API}/conversations/{conversation_id}/messages", headers=headers, json={"content": text}
    )
    return response, events.decode(response.text) if response.status_code == 200 else []


def results_by_name(evs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["name"]: e for e in evs if e["type"] == "tool_result"}


def text_of(evs: list[dict[str, Any]]) -> str:
    return "".join(e["text"] for e in evs if e["type"] == "text_delta")
