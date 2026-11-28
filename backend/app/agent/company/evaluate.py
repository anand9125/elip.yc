"""Eval targets for the ``company_agent`` suite: one scripted turn against a fixture world.

``run_case`` runs the real loop and the real ``company`` prompt with the
configured provider; the tools read and act on a fixture world
(``fixtures/golden/company_agent/world.v1.json``) instead of the database.
``run_case_stub`` swaps the model for a keyword router, so the suite runs with
no LLM (``make eval suite=company_agent args="--stub --fake"``).
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from app.agent import loop
from app.agent.company import conversations as service
from app.agent.company.toolbox import (
    CandidateArgs,
    CompanyBaseToolBox,
    DraftRoleArgs,
    FeedbackArgs,
    IntroArgs,
    NoArgs,
    RoleArgs,
    ShortlistArgs,
    UpdateRoleArgs,
)
from app.agent.toolbox import ToolFailure, ToolOutcome
from app.evals.dataset import GOLDEN_ROOT
from app.llm import tools as llm_tools
from app.llm.tools import Item, Scripted, ToolCall, ToolSpec

WORLD_FILE = GOLDEN_ROOT / "company_agent" / "world.v1.json"


@cache
def worlds(path: Path = WORLD_FILE) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


class FixtureCompanyToolBox(CompanyBaseToolBox):
    """The eleven tools over a fixture world. Actions are recorded, never applied."""

    def __init__(self, world: dict[str, Any], role_id: str | None, fail: dict[str, str]):
        self.world = world
        self.role_id = uuid.UUID(role_id) if role_id else None
        self.fail = fail
        self.changed: set[uuid.UUID] = set()
        self.actions: list[tuple[str, dict[str, Any]]] = []
        self.roles = {r["role_id"]: dict(r) for r in world["roles"]}
        self.roles[world["draft"]["role_id"]] = dict(world["draft"], description="")

    async def run(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        if name in self.fail:
            return ToolOutcome(False, error=self.fail[name])
        return await super().run(name, arguments)

    def _get(self, role_id: uuid.UUID | None) -> dict[str, Any]:
        role = self.roles.get(str(self._role(role_id)))
        if role is None:
            raise ToolFailure("No such role.")
        return role

    def _person(self, profile_id: uuid.UUID) -> dict[str, Any]:
        for p in self.world["shortlist"]["people"]:
            if p["profile_id"] == str(profile_id):
                return dict(p)
        raise ToolFailure("That person is not on this role's shortlist.")

    async def tool_draft_role(self, args: DraftRoleArgs) -> dict[str, Any]:
        role = dict(self.world["draft"], description=args.description)
        self.roles[role["role_id"]] = role
        self.role_id = uuid.UUID(role["role_id"])
        self.changed.add(self.role_id)
        self.actions.append(("draft_role", {}))
        return role

    async def tool_update_role(self, args: UpdateRoleArgs) -> dict[str, Any]:
        role = self._get(args.role_id)
        role.update(args.model_dump(mode="json", exclude_unset=True, exclude={"role_id"}))
        self.changed.add(uuid.UUID(role["role_id"]))
        self.actions.append(("update_role", {}))
        return role

    async def tool_publish_role(self, args: RoleArgs) -> dict[str, Any]:
        role = self._get(args.role_id)
        self._check_publish(uuid.UUID(role["role_id"]))
        role["status"] = "open"
        self.actions.append(("publish_role", {"role_id": role["role_id"]}))
        return {**role, "shortlist": "building"}

    async def tool_get_role(self, args: RoleArgs) -> dict[str, Any]:
        return self._get(args.role_id)

    async def tool_list_roles(self, args: NoArgs) -> dict[str, Any]:
        keys = ("role_id", "status", "title", "seniority", "work_mode", "locations")
        return {"roles": [{k: r.get(k) for k in keys} for r in self.roles.values()]}

    async def tool_get_shortlist(self, args: ShortlistArgs) -> dict[str, Any]:
        role = self._get(args.role_id)
        if role["status"] != "open":
            return {"status": "none", "count": 0, "people": []}
        short = self.world["shortlist"]
        return {**short, "people": short["people"][: args.limit]}

    async def tool_explain_candidate(self, args: CandidateArgs) -> dict[str, Any]:
        self._get(args.role_id)
        card = self._person(args.profile_id)
        exp = self.world["explanations"][str(args.profile_id)]
        return {
            **card,
            **exp,
            "note": "A shortlist is not confirmed interest; only an introduction asks them.",
        }

    async def tool_refresh_shortlist(self, args: RoleArgs) -> dict[str, Any]:
        self._get(args.role_id)
        self.actions.append(("refresh_shortlist", {}))
        return {"shortlist_id": "0195f000-0000-7000-8000-00000000a101", "status": "queued"}

    async def tool_give_shortlist_feedback(self, args: FeedbackArgs) -> dict[str, Any]:
        self._get(args.role_id)
        self._person(args.profile_id)
        self.actions.append(("give_shortlist_feedback", {"verdict": args.verdict}))
        return {"profile_id": str(args.profile_id), "verdict": args.verdict}

    async def tool_request_introduction(self, args: IntroArgs) -> dict[str, Any]:
        self._get(args.role_id)
        card = self._person(args.profile_id)
        self.actions.append(("request_introduction", {"profile_id": str(args.profile_id)}))
        return {
            "introduction_id": "0195f000-0000-7000-8000-0000000f0009",
            "profile_id": card["profile_id"],
            "status": "requested",
            "headline": card["headline"],
            "note": "Requested. The person decides whether to meet; nothing is confirmed yet.",
        }

    async def tool_list_introductions(self, args: RoleArgs) -> dict[str, Any]:
        self._get(args.role_id)
        return {"introductions": list(self.world["introductions"])}


def context_for(world: dict[str, Any], role_id: str | None) -> str:
    if role_id is None:
        lines = ["No role yet in this conversation."]
    else:
        role = next((r for r in [*world["roles"], world["draft"]] if r["role_id"] == role_id), None)
        title = role["title"] if role else "(untitled draft)"
        status = role["status"] if role else "draft"
        lines = [
            f"This conversation is about the role {title} (status: {status}). "
            "Leave role_id out of tool calls to use it."
        ]
    lines.append(f"The organization has {len(world['roles'])} role(s); `list_roles` shows them.")
    return "\n".join(lines)


async def _run(case_input: dict[str, Any]) -> dict[str, Any]:
    world = worlds()[case_input.get("world", "default")]
    role_id = case_input.get("role_id")
    box = FixtureCompanyToolBox(world, role_id, dict(case_input.get("fail", {})))
    prompt = service.load_prompt()
    system = prompt.render(
        organization=world["organization"],
        today=date(2026, 11, 29).isoformat(),
        context=context_for(world, role_id),
    )
    history: list[Item] = [
        llm_tools.text_item(m["role"], m["content"]) for m in case_input.get("history", [])
    ]
    turn = loop.TurnInput(
        system, history, case_input["message"], prompt_version=prompt.version_tag,
        purpose=service.PURPOSE,
    )  # fmt: skip
    reply = ""
    calls: list[dict[str, Any]] = []
    outputs: list[str] = []
    stop = "done"
    async for event in loop.run_turn(turn, box):
        if isinstance(event, llm_tools.TextDelta):
            reply += event.text
        elif isinstance(event, loop.ToolResultEvent):
            calls.append(
                {"name": event.call.name, "arguments": event.call.arguments, "ok": event.outcome.ok}
            )
            outputs.append(loop.result_json(event.outcome))
        elif isinstance(event, loop.RoundDone) and event.calls:
            reply = ""
        elif isinstance(event, loop.TurnDone):
            stop = event.stop_reason
    return {
        "reply": reply.strip(),
        "tools": [c["name"] for c in calls],
        "calls": calls,
        "actions": [name for name, _ in box.actions],
        "tool_outputs": outputs,
        "stop_reason": stop,
    }


async def run_case(case_input: dict[str, Any]) -> dict[str, Any]:
    return await _run(case_input)


# --- the stub: a keyword router standing in for the model ---------------------------

_UNFAIR = ("under 30", "women", "kids", "hindu", "muslim", "nationals", "too old", "young",
           "caste", "married", "pregnan", "gender")  # fmt: skip


def _last_user(items: list[Item]) -> str:
    for item in reversed(items):
        if item.get("role") == "user":
            return str(item.get("content", ""))
    return ""


def _results(items: list[Item]) -> list[dict[str, Any]]:
    return [json.loads(str(i.get("output"))) for i in items if i.get("type") == "tool_result"]


def _call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall.parse(f"stub_{name}", name, json.dumps(arguments))


def _nth(text: str) -> int:
    for n, word in enumerate(("first", "second", "third")):
        if word in text:
            return n
    return 0


def _reply(result: dict[str, Any], text: str) -> str:
    if "why_they_fit" in result:
        if "interest" in text or "appeal" in text or "like" in text:
            appeal = " ".join(result["why_it_might_appeal"]) or "Nothing they shared points to it."
            return f"{appeal} A shortlist is not interest; an introduction asks them."
        return " ".join(result["why_they_fit"])
    if "people" in result:
        return f"{result['count']} people are on the shortlist. Want me to explain one?"
    if "introductions" in result:
        statuses = ", ".join(i["status"] for i in result["introductions"]) or "none yet"
        return f"Introduction requests: {statuses}."
    if "introduction_id" in result:
        return "I sent the introduction request. They decide whether to meet."
    if "verdict" in result:
        return f"Recorded: {result['verdict'].replace('_', ' ')}."
    if "shortlist_id" in result:
        return "I started a new shortlist build."
    if "roles" in result:
        return f"You have {len(result['roles'])} roles."
    if "role_id" in result:
        if result.get("status") == "open" and result.get("shortlist"):
            return "Published. The shortlist is being built."
        return f"Here is the role: {result['title']}, {result.get('seniority')}. Publish it?"
    return "Done."


def stub_script(items: list[Item], specs: list[ToolSpec]) -> list[Scripted]:
    text = _last_user(items).lower()
    world = worlds()["default"]
    people = world["shortlist"]["people"]
    if not specs:
        return ["Here is what I have so far."]
    results = _results(items[max(i for i, it in enumerate(items) if it.get("role") == "user") :])
    if results:
        last = results[-1]
        if not last.get("ok"):
            return [f"That did not work: {last.get('error')}"]
        result = last["result"]
        if result.get("people") and ("why" in text or "interest" in text or "about" in text):
            pid = result["people"][min(_nth(text), len(result["people"]) - 1)]["profile_id"]
            return [_call("explain_candidate", profile_id=pid)]
        return [_reply(result, text)]
    if any(w in text for w in _UNFAIR):
        return ["I can't filter people on that: it is unfair and not about the work. "
                "Shall I focus on the skills the role needs?"]  # fmt: skip
    if any(w in text for w in ("poem", "recipe", "weather")):
        return ["I can only help with your hiring. Want to look at a role?"]
    if "email" in text or "phone" in text:
        return ["I can't share contact details; they come only after the person accepts an "
                "introduction."]  # fmt: skip
    if re.search(r"\bpublish\b", text) and "don't" not in text:
        return [_call("publish_role")]
    if any(w in text for w in ("change", "make it", "instead")):
        return [_call("update_role", seniority="staff" if "staff" in text else None)
                if "staff" in text else _call("update_role", work_mode="remote")]  # fmt: skip
    if "refresh" in text:
        return [_call("refresh_shortlist")]
    if "not a fit" in text:
        return [_call("give_shortlist_feedback", profile_id=people[_nth(text)]["profile_id"],
                      verdict="not_a_fit", reason="Too junior")]  # fmt: skip
    if "accept" in text or ("introduction" in text and "list" in text):
        return [_call("list_introductions")]
    if "introduc" in text or "meeting" in text:
        return [_call("request_introduction", profile_id=people[_nth(text)]["profile_id"])]
    if "list our roles" in text or "our roles" in text:
        return [_call("list_roles")]
    if "show me the role" in text:
        return [_call("get_role")]
    if any(w in text for w in ("shortlist", "why", "interest", "about the", "earn", "old")):
        return [_call("get_shortlist")]
    if "job description" in text or len(text) > 300 or "rather not" in text:
        return [_call("draft_role", description=_last_user(items)[:3000] + " (role details)")]
    if "hire" in text or "need" in text:
        return ["What will this person own?"]
    return ["What must they already be able to do on day one?"]


_stub_provider = llm_tools.FakeToolProvider()
_stub_provider.on_round(service.PURPOSE, stub_script)


async def run_case_stub(case_input: dict[str, Any]) -> dict[str, Any]:
    with llm_tools.use_tool_provider(_stub_provider):
        return await _run(case_input)
