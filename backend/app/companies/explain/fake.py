"""A product-shaped reply for ``companies.explain`` on the fake provider (tests, ``make e2e``).

It quotes the first PERSON line and the role's title, cites the first WANT, and
adds one ungrounded reason and one private-sounding line, so the grounding
check has something to drop.
"""

from __future__ import annotations

import re
from typing import Any

from app.llm import Message


def _section(content: str, name: str) -> str:
    found = re.search(rf"{name}:\n(.*?)(?=\n\n[A-Z]+:\n|\Z)", content, re.S)
    return found.group(1) if found else ""


def fake_reply(messages: list[Message]) -> dict[str, Any]:
    content = messages[-1]["content"]
    person = [ln for ln in _section(content, "PERSON").splitlines() if ": " in ln]
    first = person[0].split(": ", 1)[1] if person else "experience"
    title = re.search(r"^Title: (.+)$", _section(content, "ROLE"), re.M)
    want = re.search(r"^(w\d+): (.+)$", _section(content, "WANTS"), re.M)
    return {
        "headline": f"Background fits: {first[:60]}",
        "reasons": [
            {"claim": "Their background matches what the role needs.", "quote": first[:80]},
            {"claim": "Won a Nobel prize.", "quote": "won a Nobel prize in 2019"},
        ],
        "to_check": [
            {
                "claim": "Check depth against the role as posted.",
                "quote": title[1][:50] if title else "the role",
            },
        ],
        "appeal": (
            [
                {"claim": f"The role may suit them: they are {want[2]}.", "want_id": want[1]},
                {"claim": "Their salary of 45 lakh is met.", "want_id": want[1]},
            ]
            if want
            else []
        ),
    }
