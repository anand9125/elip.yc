"""Fake replies for the company side on the fake provider (``make e2e``, P3-S8).

* ``companies.role_intake``: reads the description with plain rules (title, level,
  work mode, known cities, known skills, "40 to 55 lakh") instead of returning
  "fake" for every field.
* ``agent.company_turn``: a short intake interview; once the member has said
  enough it calls ``draft_role`` and repeats the role back; "publish" calls
  ``publish_role``; "shortlist" calls ``get_shortlist``; "introduction" calls
  ``request_introduction`` for the first person. Replies name only what a tool
  returned.

Never used with a real provider.
"""

from __future__ import annotations

import json
import re
from itertools import count
from typing import Any

from app.llm import Message
from app.llm import tools as llm_tools

_CITIES = {
    "bengaluru": ("Bengaluru", "IN"),
    "bangalore": ("Bengaluru", "IN"),
    "mumbai": ("Mumbai", "IN"),
    "pune": ("Pune", "IN"),
    "hyderabad": ("Hyderabad", "IN"),
    "delhi": ("Delhi", "IN"),
    "chennai": ("Chennai", "IN"),
    "london": ("London", "GB"),
    "berlin": ("Berlin", "DE"),
    "new york": ("New York", "US"),
    "san francisco": ("San Francisco", "US"),
}
_SKILLS = [
    "Python", "Go", "Java", "Kotlin", "TypeScript", "React", "PostgreSQL", "Kafka",
    "AWS", "Kubernetes", "Terraform", "Redis", "gRPC", "Figma", "SQL",
]  # fmt: skip
_LEVELS = [
    ("principal", "staff"), ("staff", "staff"), ("lead", "staff"), ("senior", "senior"),
    ("junior", "entry"), ("intern", "intern"), ("manager", "manager"), ("director", "director"),
]  # fmt: skip
_TITLE = re.compile(
    r"\b((?:senior|staff|principal|lead|junior)?\s*(?:backend|frontend|full[- ]stack|data|"
    r"platform|software|product|ml|machine learning)?\s*"
    r"(?:engineer|designer|developer|manager|scientist|analyst))\b",
    re.I,
)
_LAKH = re.compile(r"(\d+)\s*(?:to|-|–)\s*(\d+)\s*lakh", re.I)


def read_role(text: str) -> dict[str, Any]:
    """The ``RoleIntake`` fields a careful reader would take from ``text``."""
    lowered = text.lower()
    title_match = _TITLE.search(text)
    title = " ".join(w.capitalize() for w in title_match.group(1).split()) if title_match else None
    seniority = next((lvl for word, lvl in _LEVELS if re.search(rf"\b{word}\b", lowered)), None)
    work_mode = next(
        (m for m in ("remote", "hybrid", "onsite") if m in lowered.replace("on-site", "onsite")),
        None,
    )
    cities = [c for key, c in _CITIES.items() if key in lowered]
    locations = list(dict.fromkeys(c[0] for c in cities))
    countries = list(dict.fromkeys(c[1] for c in cities))
    skills = [s for s in _SKILLS if re.search(rf"(?<![\w]){re.escape(s.lower())}(?![\w])", lowered)]
    pay = _LAKH.search(text)
    low, high = (int(pay.group(1)) * 100_000, int(pay.group(2)) * 100_000) if pay else (None, None)
    role_type = (
        "design" if "design" in lowered else "engineering" if "engineer" in lowered else None
    )
    first = re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0][:300]
    return {
        "title": title,
        "seniority": seniority,
        "work_mode": work_mode,
        "employment_type": "full_time" if "full" in lowered and "time" in lowered else None,
        "locations": locations,
        "country_codes": countries,
        "salary_min": low,
        "salary_max": high,
        "salary_currency": "INR" if pay else None,
        "salary_quote": pay.group(0) if pay else None,
        "role_type": role_type,
        "industry": None,
        "skills": skills,
        "summary": first or None,
    }


def intake_reply(messages: list[Message]) -> dict[str, Any]:
    content = str(messages[-1]["content"])
    return read_role(content.split("ROLE DESCRIPTION:\n", 1)[-1])


# --- agent.company_turn ---------------------------------------------------------------

QUESTIONS = [
    "What will this person own, and what should they be responsible for?",
    "What must they already be able to do on day one?",
    "Where will they work, and is it onsite, hybrid or remote?",
    "What level is it, and is there a pay range you want to state?",
]


def _users(items: list[llm_tools.Item]) -> list[str]:
    return [str(i.get("content", "")) for i in items if i.get("role") == "user"]


def _results(items: list[llm_tools.Item]) -> list[tuple[str, dict[str, Any]]]:
    """(tool name, parsed output) after the newest user message."""
    user_at = max((n for n, i in enumerate(items) if i.get("role") == "user"), default=-1)
    names = {
        str(i.get("call_id")): str(i.get("name"))
        for i in items[user_at + 1 :]
        if i.get("type") == "tool_call"
    }
    out = []
    for item in items[user_at + 1 :]:
        if item.get("type") == "tool_result":
            try:
                parsed = json.loads(str(item.get("output", "{}")))
            except json.JSONDecodeError:
                parsed = {}
            out.append((names.get(str(item.get("call_id")), ""), parsed))
    return out


_ids = count(1)


def _call(name: str, args: dict[str, Any]) -> llm_tools.Scripted:
    return llm_tools.ToolCall.parse(f"fake-{name}-{next(_ids)}", name, json.dumps(args))


def _repeat_back(role: dict[str, Any]) -> str:
    where = ", ".join(role.get("locations") or []) or "location not stated"
    mode = role.get("work_mode") or "work mode not stated"
    skills = ", ".join(role.get("skills") or []) or "no skills listed"
    pay = "pay not stated"
    if role.get("salary_min") and role.get("salary_max"):
        pay = f"{role['salary_currency']} {role['salary_min']:,}–{role['salary_max']:,} a year"
    return (
        f"Here is the draft:\n\n- **{role.get('title') or 'Untitled role'}** "
        f"({role.get('seniority') or 'level not stated'})\n- {mode}, {where}\n"
        f"- Skills: {skills}\n- {pay}\n\nShall I publish it, or change anything?"
    )


def company_round(
    items: list[llm_tools.Item], specs: list[llm_tools.ToolSpec]
) -> list[llm_tools.Scripted]:
    users = _users(items)
    text = users[-1].lower() if users else ""
    results = _results(items)
    if results:
        name, payload = results[-1]
        raw = payload.get("result")
        result: dict[str, Any] = raw if isinstance(raw, dict) else payload
        if payload.get("ok") is False or "error" in payload:
            return ["That did not work: " + str(payload.get("error", "the tool failed")) + "."]
        if name in ("draft_role", "update_role"):
            return [_repeat_back(result)]
        if name == "publish_role":
            return [
                f"**{result.get('title')}** is published. Matching has started; the shortlist "
                "appears on the role page in a minute or two."
            ]
        if name == "get_shortlist":
            people = result.get("people") or []
            if not people:
                return ["Nobody is on the shortlist yet. It is still being built, or no one fits."]
            first = people[0]
            return [
                f"The shortlist has {len(people)} people. The first is a {first.get('headline')}"
                f" ({first.get('location') or 'location not given'}). Want an introduction?"
            ]
        if name == "request_introduction":
            return [
                "I sent the introduction request. They decide whether to meet; nothing is "
                "scheduled yet, and you see their contact details only if they accept."
            ]
        return ["Done."]
    if "publish" in text:
        return [_call("publish_role", {})]
    if "shortlist" in text:
        return [_call("get_shortlist", {})]
    if "introduc" in text:
        pid = _last_profile_id(items)
        if pid:
            return [_call("request_introduction", {"profile_id": pid})]
        return [_call("get_shortlist", {})]
    asked = len(users) - 1
    if asked < len(QUESTIONS):
        return [QUESTIONS[asked]]
    return [_call("draft_role", {"description": "\n".join(users)})]


def _last_profile_id(items: list[llm_tools.Item]) -> str | None:
    for item in reversed(items):
        if item.get("type") == "tool_result":
            try:
                parsed = json.loads(str(item.get("output", "{}")))
            except json.JSONDecodeError:
                continue
            raw = parsed.get("result")
            people = raw.get("people") if isinstance(raw, dict) else None
            if people:
                return str(people[0].get("profile_id"))
    return None
