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
* ``agent.turn``: a short interview with a numbered list; on "match" it calls
  ``get_matches`` and then answers from the tool result only.
* ``agent.memory.extract``: a sentence with "never", "no ..." or "only" is
  stored as a dealbreaker in the person's words; "changed my mind" drops the
  most recent rule.
* ``delivery.tailor_resume``: three grounded edits (summary, first bullet,
  skills order) and one invented employer that grounding must drop.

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
from app.llm import tools as llm_tools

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


# --- agent.turn ----------------------------------------------------------------------

INTERVIEW = (
    "Thanks. To find the right jobs I need to know three things:\n\n"
    "1. **What you want next**: the role and level.\n"
    "2. **Your dealbreakers**: what you would never take.\n"
    "3. **Relocation**: whether you would move, and where.\n\n"
    "Start with the first one."
)


# What the e2e asks for to see a wide table and a long word at phone width.
TABLE = (
    "How I work for you:\n\n"
    "| Step | What happens | Where you see it |\n"
    "|---|---|---|\n"
    "| Search | I read every open job against your profile and your dealbreakers | Matches |\n"
    "| Explain | Each kept job says why it fits and what to check before applying | Match card |\n"
    "| Tailor | I reword your resume for one job and you approve every change | Resume |\n\n"
    "A long word, for the layout: Supercalifragilisticexpialidociousnessandthensomemorelettersuntilitoverflows."
)


def _this_turn(items: list[llm_tools.Item]) -> tuple[str, list[dict[str, Any]]]:
    """The newest user message and the tool results that followed it, parsed."""
    user_at = max((i for i, item in enumerate(items) if item.get("role") == "user"), default=-1)
    text = str(items[user_at].get("content", "")) if user_at >= 0 else ""
    results: list[dict[str, Any]] = []
    for item in items[user_at + 1 :]:
        if item.get("type") == "tool_result":
            try:
                results.append(json.loads(str(item.get("output", "{}"))))
            except json.JSONDecodeError:
                results.append({})
    return text, results


def _learned(items: list[llm_tools.Item]) -> list[str]:
    system = next((str(i.get("content", "")) for i in items if i.get("role") == "system"), "")
    return [
        line.removeprefix("- learned: ")
        for line in system.splitlines()
        if line.startswith("- learned: ")
    ]


def agent_round(
    items: list[llm_tools.Item], specs: list[llm_tools.ToolSpec]
) -> list[llm_tools.Scripted]:
    text, results = _this_turn(items)
    lowered = text.lower()
    offered = {s.name for s in specs}
    if "table" in lowered:
        return [TABLE]
    if "match" in lowered and not results and "get_matches" in offered:
        return [llm_tools.ToolCall.parse("fake-get-matches", "get_matches", '{"limit": 3}')]
    if results:
        result = results[-1].get("result") or {}
        matches = result.get("matches") if isinstance(result, dict) else None
        if isinstance(matches, list):
            if not matches:
                return ["You have no kept matches yet. Press **Find matches** on the Matches page."]
            return [f"You have {len(matches)} kept matches. The cards show each one."]
        return ["Done. The tool result is above."]
    learned = _learned(items)
    if learned:
        return ["Got it. " + " ".join(learned) + " Tell me if that is wrong."]
    return [INTERVIEW]


# --- agent.memory.extract -------------------------------------------------------------

_HARD = re.compile(r"\b(never|no|only|won't|will not|don't want)\b", re.I)
_CHANGED = re.compile(r"changed my mind|is fine now|fine again|okay now", re.I)
_REF = re.compile(r"^(p\d+): ", re.M)


def _op(action: str, statement: str, target: str | None = None) -> dict[str, Any]:
    return {
        "action": action,
        "target": target,
        "kind": "dealbreaker" if action != "close" else None,
        "dimension": "other" if action != "close" else None,
        "operator": "matches" if action != "close" else None,
        "values": [],
        "countries": [],
        "cities": [],
        "amount": None,
        "currency": None,
        "text": statement if action != "close" else None,
        "weight": None,
        "statement": statement,
    }


def memory_reply(messages: list[Message]) -> dict[str, Any]:
    content = messages[-1]["content"]
    new = content.split("NEW MESSAGE from the person:\n", 1)[-1].strip()
    remembered = content.split("Recent conversation", 1)[0]
    refs = _REF.findall(remembered)
    if _CHANGED.search(new) and refs:
        return {"operations": [_op("close", new, refs[-1])], "clarify": None}
    ops = [
        _op("add", sentence.strip())
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", new)
        if sentence.strip() and _HARD.search(sentence)
    ]
    return {"operations": ops, "clarify": None}


# --- delivery.tailor_resume ------------------------------------------------------------


def tailor_reply(messages: list[Message]) -> dict[str, Any]:
    content = messages[-1]["content"]
    profile = content.split("PROFILE:\n", 1)[-1].split("\n\nRESUME TEXT:", 1)[0]
    summary = profile.split("SUMMARY:\n", 1)[-1].split("\n\nEXPERIENCE:", 1)[0].strip()
    bullet = re.search(r"^\s+\[0\.0\] (.+)$", profile, re.M)
    skills_line = re.search(r"^SKILLS: (.+)$", profile, re.M)
    asked = re.search(r"^Skills asked for: (.+)$", content, re.M)
    edits: list[dict[str, Any]] = []
    if summary and summary != "(none)":
        edits.append(
            {
                "section": "summary",
                "before": summary,
                "after": summary.rstrip(".") + ", and I care about the people who use my work.",
                "reason": "Shows how you work, which the job asks about.",
            }
        )
    if bullet:
        before = bullet.group(1).strip()
        edits.append(
            {
                "section": "experience",
                "experience_index": 0,
                "bullet_index": 0,
                "before": before,
                "after": before.rstrip(".") + ", working closely with the wider team.",
                "reason": "The job values collaboration.",
            }
        )
        edits.append(
            {
                "section": "experience",
                "experience_index": 0,
                "bullet_index": 0,
                "before": before,
                "after": before.rstrip(".") + " for Globex Corporation.",
                "reason": "Names a well-known client.",
            }
        )
    if skills_line:
        skills = [x.strip() for x in skills_line.group(1).split(",") if x.strip()]
        wanted = {x.strip().lower() for x in (asked.group(1).split(",") if asked else [])}
        ordered = sorted(skills, key=lambda x: x.lower() not in wanted)
        if ordered == skills:
            ordered = skills[::-1]
        if len(skills) > 1:
            edits.append(
                {
                    "section": "skills",
                    "before": ", ".join(skills),
                    "after": ", ".join(ordered),
                    "reason": "Puts the skills this job names first.",
                }
            )
    return {"edits": edits}


def install() -> None:
    """Register the replies when the fake provider and ``FAKE_REPLIES`` are both on."""
    settings = get_settings()
    if settings.llm_provider != "fake" or not settings.fake_replies:
        return
    llm.fake_llm.on_structured("people.parse_resume", parse_reply)
    llm.fake_llm.on_structured("match.judge", judge_reply)
    from app.companies.explain.fake import fake_reply as explain_reply  # P3-S6

    llm.fake_llm.on_structured("companies.explain", explain_reply)
    llm.fake_llm.on_structured("agent.memory.extract", memory_reply)
    llm.fake_llm.on_structured("delivery.tailor_resume", tailor_reply)
    llm_tools.fake_tools.on_round("agent.turn", agent_round)
    from app.core import fake_company  # P3-S8

    llm.fake_llm.on_structured("companies.role_intake", fake_company.intake_reply)
    llm_tools.fake_tools.on_round("agent.company_turn", fake_company.company_round)
    logger.info("fake replies installed for the e2e")
