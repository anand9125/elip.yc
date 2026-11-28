"""Write one company explanation: one ``smart``-tier structured call, then grounding in code.

Inputs are only what a company may see: the role, the ``CompanyProfileView``
and the person's shareable wants (:mod:`.wants`). Salary floors, dealbreakers,
blocked employers, reasons for leaving and the person's own words are never
given to the model, so they cannot be written.

Grounding (every line the model wrote is checked, and dropped when it fails):

* a reason's quote must be in the person's company view; a check's quote must
  be in the role; an appeal must name a shareable want by id;
* no line may carry a number that its sources do not have, an email, phone
  number or link, talk about pay, or say the person is interested or
  available (a shortlist is not interest).

Then code adds an appeal line for every want the role's structured fields
meet ("The role is hybrid, and they are open to hybrid or remote work"), so
the appeal does not depend on the model alone.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app import llm
from app.companies.explain.schemas import (
    AppealItem,
    CheckItem,
    CompanyExplanation,
    ExplainDraft,
    FitReason,
)
from app.companies.explain.wants import Want, satisfied, shareable_wants
from app.companies.roles.privacy import scrub_text
from app.contracts import CompanyProfileView, PreferenceData
from app.llm import Message, prompts

PURPOSE = "companies.explain"
PROMPT_NAME = "company_explain"
PROMPT_ROOT = Path(__file__).resolve().parents[1]  # app/companies -> prompts in explain/
MAX_ROLE_TEXT = 6000
MAX_REASONS = 4
MAX_CHECKS = 3
MAX_APPEAL = 3
FALLBACK_HEADLINE = "On the shortlist for this role."

_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"',
                         "–": "-", "—": "-"})  # fmt: skip
_NUMBER = re.compile(r"\d[\d,.]*")
_PAY = re.compile(
    r"(?i)\b(salary|salaries|pay|paid|compensation|ctc|lakhs?|crores?|lpa|package|"
    r"base pay|equity|bonus|stipend)\b"
)
_INTEREST = re.compile(
    r"(?i)\b(is|are|seems?|would be|will be)\s+(very\s+)?(interested|keen|excited|eager|"
    r"available|open to (this|the) (role|job|position|offer))\b"
    r"|\b(has|have) (applied|expressed interest)\b|\bwants? (this|the) (role|job)\b"
)


def load_prompt(version: int | None = None) -> prompts.Prompt:
    return prompts.load("explain", PROMPT_NAME, version, root=PROMPT_ROOT)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_QUOTES)).strip().lower()


# --- rendering the inputs -----------------------------------------------------------


def render_person(view: CompanyProfileView) -> str:
    lines: list[str] = []

    def add(label: str, value: Any) -> None:
        if value not in (None, "", []):
            lines.append(f"{label}: {value}")

    add("Headline", view.headline)
    add("Summary", view.summary)
    add("Current", " at ".join(x for x in (view.current_title, view.current_company) if x))
    add("Seniority", view.seniority.value if view.seniority else None)
    add("Years of experience", view.years_experience)
    add("Location", view.location)
    add("Work authorization", view.work_authorization)
    if view.experiences:
        lines.append("Experience:")
        for e in view.experiences:
            when = "-".join(
                d.strftime("%Y-%m") for d in (e.start_date, e.end_date) if d is not None
            ) or ("current" if e.is_current else "")
            lines.append(f"- {e.title} at {e.company}" + (f" ({when})" if when else ""))
            lines += [f"  - {b}" for b in e.bullets]
    if view.education:
        lines.append("Education:")
        for ed in view.education:
            lines.append("- " + ", ".join(x for x in (ed.degree, ed.field, ed.institution) if x))
    if view.skills:
        lines.append("Skills: " + ", ".join(s.name for s in view.skills))
    return "\n".join(lines)


def render_role(fields: Any, description: str) -> str:
    lines: list[str] = []

    def add(label: str, value: Any) -> None:
        value = getattr(value, "value", value)
        if value not in (None, "", []):
            lines.append(f"{label}: {', '.join(value) if isinstance(value, list) else value}")

    add("Title", fields.title)
    add("Seniority", fields.seniority)
    add("Work mode", fields.work_mode)
    add("Locations", fields.locations)
    add("Kind of work", fields.role_type)
    add("Industry", fields.industry)
    add("Skills", fields.skills)
    add("Summary", fields.summary)
    lines.append(f"Description:\n{description[:MAX_ROLE_TEXT]}")
    return "\n".join(lines)


def render_wants(wants: Sequence[Want]) -> str:
    return "\n".join(f"{w.id}: {w.text}" for w in wants) or "(none)"


def build_messages(role_text: str, person_text: str, wants: Sequence[Want]) -> list[Message]:
    return [
        {"role": "system", "content": load_prompt().text},
        {
            "role": "user",
            "content": (
                f"ROLE:\n{role_text}\n\nPERSON:\n{person_text}\n\nWANTS:\n{render_wants(wants)}"
            ),
        },
    ]


# --- grounding ----------------------------------------------------------------------


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in _NUMBER.findall(text)}


def clean_line(text: str, sources: str) -> str | None:
    """The line, or None when it may not be shown to a company."""
    line = " ".join(text.split())
    if not line or len(line) > 400:
        return None
    if scrub_text(line) != line or _PAY.search(line) or _INTEREST.search(line):
        return None
    if _numbers(line) - _numbers(sources):
        return None
    return line


def _quoted(quote: str, source_norm: str) -> bool:
    q = norm(quote).strip(" .\"'")
    return len(q) >= 4 and q in source_norm


def ground(
    draft: ExplainDraft,
    *,
    role_text: str,
    person_text: str,
    wants: Sequence[Want],
    fields: Any,
    prompt_version: str | None,
) -> CompanyExplanation:
    person_norm, role_norm = norm(person_text), norm(role_text)
    both = f"{person_text}\n{role_text}"
    by_id = {w.id: w for w in wants}
    dropped = 0

    reasons: list[FitReason] = []
    for r in draft.reasons:
        text = clean_line(r.claim, person_text)
        if text and _quoted(r.quote, person_norm) and len(reasons) < MAX_REASONS:
            reasons.append(FitReason(text=text, evidence=" ".join(r.quote.split())))
        else:
            dropped += 1

    checks: list[CheckItem] = []
    for c in draft.to_check:
        text = clean_line(c.claim, both)
        if text and _quoted(c.quote, role_norm) and len(checks) < MAX_CHECKS:
            checks.append(CheckItem(text=text, evidence=" ".join(c.quote.split())))
        else:
            dropped += 1

    appeal: list[AppealItem] = []
    used: set[str] = set()
    for a in draft.appeal:
        want = by_id.get(a.want_id.strip())
        text = clean_line(a.claim, both)
        if want and text and want.id not in used and len(appeal) < MAX_APPEAL:
            appeal.append(AppealItem(text=text, want=want.text, source="model"))
            used.add(want.id)
        else:
            dropped += 1
    for want in wants:
        if want.id in used or len(appeal) >= MAX_APPEAL:
            continue
        line = satisfied(want, fields)
        if line:
            appeal.append(AppealItem(text=line, want=want.text, source="code"))
            used.add(want.id)

    headline = clean_line(draft.headline, person_text)
    if headline is None:
        dropped += 1
        headline = reasons[0].text if reasons else FALLBACK_HEADLINE
    return CompanyExplanation(
        headline=headline,
        reasons=reasons,
        to_check=checks,
        appeal=appeal,
        wants=[w.text for w in wants],
        dropped=dropped,
        prompt_version=prompt_version,
    )


async def explain(
    fields: Any,
    description: str,
    view: CompanyProfileView,
    preferences: Sequence[PreferenceData],
) -> CompanyExplanation:
    """The company explanation for one (role, person) pair. Raises ``app.llm.LlmError``
    or ``StructuredOutputError`` when the call fails."""
    wants = shareable_wants(preferences)
    role_text = render_role(fields, description)
    person_text = render_person(view)
    prompt = load_prompt()
    draft = await llm.structured(
        build_messages(role_text, person_text, wants),
        ExplainDraft,
        purpose=PURPOSE,
        model="smart",
        prompt_version=prompt.version_tag,
        max_output_tokens=1200,
    )
    return ground(
        draft,
        role_text=role_text,
        person_text=person_text,
        wants=wants,
        fields=fields,
        prompt_version=prompt.version_tag,
    )
