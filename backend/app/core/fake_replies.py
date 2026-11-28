"""Canned replies for a running server on the fake LLM provider (``make e2e``).

With ``LLM_PROVIDER=fake`` the gateway answers structured calls with a reply
built from the schema's types, which is enough for unit tests but not for a
browser walking the product: the resume parser would return "fake" for every
field and the match judge has no default at all. When ``FAKE_REPLIES=true``
the API and the worker register these instead:

* ``people.parse_resume``: the fixture profile whose email is in the resume
  text (``fixtures/resumes/<slug>.profile.json``), so the e2e sees real
  experience, education and skills; otherwise an almost empty profile.
* ``match.judge``: keep every pair as a ``fit``, citing the first profile
  line and the job title, and put the first unsettled fact in ``to_check``.

Never used with a real provider.
"""

from __future__ import annotations

import json
import logging
import re
from functools import cache
from pathlib import Path
from typing import Any

from app import llm
from app.core.config import get_settings
from app.llm import Message

logger = logging.getLogger(__name__)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "resumes"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


@cache
def _profiles_by_email() -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(FIXTURES.glob("*.profile.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        email = (data.get("contact") or {}).get("email")
        if email:
            found[email.lower()] = data
    return found


def _month(value: str | None) -> str | None:
    return value[:7] if value else None


def parse_reply(messages: list[Message]) -> dict[str, Any]:
    text = messages[-1]["content"]
    emails = [e.lower() for e in _EMAIL.findall(text)]
    profile = next((_profiles_by_email()[e] for e in emails if e in _profiles_by_email()), None)
    if profile is None:
        return {
            "contact": {
                "full_name": None,
                "email": emails[0] if emails else None,
                "phone": None,
                "links": [],
            },
            "headline": None,
            "summary": None,
            "years_experience": None,
            "seniority": None,
            "current_title": None,
            "current_company": None,
            "location": None,
            "country": None,
            "work_authorization": None,
            "experiences": [],
            "education": [],
            "skills": [],
        }
    return {
        "contact": {k: profile["contact"].get(k) for k in ("full_name", "email", "phone")}
        | {"links": list(profile["contact"].get("links") or [])},
        **{
            k: profile.get(k)
            for k in (
                "headline",
                "summary",
                "years_experience",
                "seniority",
                "current_title",
                "current_company",
                "location",
                "country",
                "work_authorization",
            )
        },
        "experiences": [
            {
                "company": e["company"],
                "title": e["title"],
                "location": e.get("location"),
                "start": _month(e.get("start_date")),
                "end": _month(e.get("end_date")),
                "is_current": bool(e.get("is_current")),
                "bullets": list(e.get("bullets") or []),
            }
            for e in profile.get("experiences") or []
        ],
        "education": [
            {k: e.get(k) for k in ("institution", "degree", "field", "start_year", "end_year")}
            for e in profile.get("education") or []
        ],
        # One invented skill, so the e2e can see a grounding drop shown honestly.
        "skills": [
            {"name": s["name"], "years": s.get("years")} for s in profile.get("skills") or []
        ]
        + [{"name": "Quantum Basket Weaving", "years": None}],
    }


def _section(content: str, name: str) -> str:
    match = re.search(rf"## {name}[^\n]*\n(.*?)(?=\n## |\Z)", content, re.S)
    return match.group(1) if match else ""


def judge_reply(messages: list[Message]) -> dict[str, Any]:
    content = messages[-1]["content"]
    profile_line = (_section(content, "Profile").strip().splitlines() or [""])[0]
    job_title = (_section(content, "Job").strip().splitlines() or [""])[0].removeprefix("Title: ")
    unsettled = [
        line.removeprefix("- ").strip()
        for line in _section(content, "Not settled by the job data").splitlines()
        if line.startswith("- ")
    ]
    return {
        "status": "kept",
        "label": "fit",
        "headline_reason": f"Your background lines up with {job_title[:60]}.",
        "reasons": [{"claim": "Your background", "source": "profile", "quote": profile_line[:60]}],
        "gaps": [{"claim": "The role as posted", "quote": job_title[:50]}],
        "to_check": unsettled[:1],
        "appeal": None,
        "ruled_out_reason": None,
        "broken_rule": None,
    }


def install() -> None:
    """Register the replies when the fake provider and ``FAKE_REPLIES`` are both on."""
    settings = get_settings()
    if settings.llm_provider != "fake" or not settings.fake_replies:
        return
    llm.fake_llm.on_structured("people.parse_resume", parse_reply)
    llm.fake_llm.on_structured("match.judge", judge_reply)
    from app.companies.explain.fake import fake_reply as explain_reply  # P3-S6

    llm.fake_llm.on_structured("companies.explain", explain_reply)
    logger.info("fake replies installed for the e2e")
