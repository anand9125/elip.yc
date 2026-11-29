"""Enrichment: a raw posting in, the structured fields of ``JobData`` out.

One ``fast``-tier structured call per posting. The model's answer is then
checked against the posting: a work mode or a salary is kept only when the
words it quotes as evidence are really in the posting (or the board stated
it), so the index never holds a guessed salary or work mode.

Eval target (decision B22): ``app.jobs.enrich:enrich_posting``.
"""

from __future__ import annotations

import re
from functools import cache
from typing import Literal

from pydantic import BaseModel, Field

from app import llm
from app.contracts import (
    CompanyData,
    EmploymentType,
    Industry,
    JobData,
    RoleType,
    Seniority,
    WorkMode,
)
from app.jobs.connectors import RawPosting
from app.llm import prompts

PROMPT_NAME = "job_enrichment"
PROMPT_VERSION = f"{PROMPT_NAME}.v2"
PURPOSE = "jobs.enrich"

HEAD_CHARS = 4000
TAIL_CHARS = 1500
MAX_SKILLS = 15
REASONING_EFFORT = "none"
MIN_YEARLY = 1000  # a yearly salary below this is a per-hour or per-day figure


@cache
def load_prompt(version: str = PROMPT_VERSION) -> str:
    """The enrichment system prompt, through the registry (``app.llm.prompts``)."""
    name, _, number = version.partition(".")
    return prompts.load("jobs", name, int(number.removeprefix("v"))).text


class EnrichmentResult(BaseModel):
    """What the model returns. Checked and mapped to ``JobData`` afterwards."""

    seniority: Seniority | None
    employment_type: EmploymentType | None
    role_type: RoleType | None
    industry: Industry | None
    work_mode: WorkMode | None
    work_mode_evidence: str | None
    locations: list[str] = Field(max_length=20)
    country_codes: list[str] = Field(max_length=20)
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    salary_period: Literal["year", "month", "hour"] | None
    salary_evidence: str | None
    skills: list[str] = Field(max_length=25)
    summary: str


# Lines about where and how the work is done. A long posting is clipped to its
# head and tail; these lines are kept from the part that is cut (v2, P1-S2 #12, #28).
_POLICY_LINE = re.compile(
    r"hybrid|remote|on[- ]?site|in[- ]office|in the office|office policy|work from home"
    r"|days? (a|per|each) week|in[- ]person|#li-(hybrid|onsite|remote)",
    re.I,
)
POLICY_CHARS = 800


def _clip(description: str) -> str:
    if len(description) <= HEAD_CHARS + TAIL_CHARS:
        return description
    middle = description[HEAD_CHARS:-TAIL_CHARS]
    kept: list[str] = []
    used = 0
    for line in middle.splitlines():
        line = line.strip()
        if line and _POLICY_LINE.search(line) and used + len(line) <= POLICY_CHARS:
            kept.append(line)
            used += len(line)
    policy = ("\n".join(kept) + "\n[...]\n") if kept else ""
    return description[:HEAD_CHARS] + "\n[...]\n" + policy + description[-TAIL_CHARS:]


def build_messages(posting: RawPosting, company: CompanyData) -> list[llm.Message]:
    facts = posting.facts()
    lines = [
        f"Company: {company.name}" + (f" ({company.domain})" if company.domain else ""),
        f"Title: {posting.title}",
        f"Locations listed by the board: {'; '.join(posting.locations) or 'none'}",
        f"Department: {facts['department'] or 'not given'}",
        f"Board says workplace: {facts['workplace'] or 'not given'}",
        f"Board says employment: {facts['employment'] or 'not given'}",
        "",
        "Posting:",
        _clip(posting.description),
    ]
    return [
        {"role": "system", "content": load_prompt()},
        {"role": "user", "content": "\n".join(lines)},
    ]


# --- checks against the posting ------------------------------------------------


def _norm(text: str) -> str:
    text = text.replace("’", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def _quoted(evidence: str | None, source: str) -> bool:
    if not evidence or len(evidence.strip()) < 3:
        return False
    return _norm(evidence) in _norm(source)


_MODE_WORDS: dict[WorkMode, re.Pattern[str]] = {
    WorkMode.REMOTE: re.compile(
        r"remote|anywhere|work from home|wfh|distributed|home[- ]based", re.I
    ),
    WorkMode.HYBRID: re.compile(r"hybrid|days? (a|per|each) week|in[- ]office|office", re.I),
    WorkMode.ONSITE: re.compile(
        r"on[- ]?site|in[- ]person|in[- ]office|office|on[- ]premise", re.I
    ),
}


def _work_mode(result: EnrichmentResult, posting: RawPosting, source: str) -> WorkMode | None:
    if posting.workplace in {m.value for m in WorkMode}:
        return WorkMode(posting.workplace)
    mode = result.work_mode
    if mode is None or not _quoted(result.work_mode_evidence, source):
        return None
    if not _MODE_WORDS[mode].search(result.work_mode_evidence or ""):
        return None
    return mode


def _numbers(text: str) -> set[int]:
    """Every amount written in ``text``: "120,000", "120k", "$1.2M", "40 lakh"."""
    found: set[int] = set()
    for match in re.finditer(r"(\d+(?:[.,]\d+)*)\s*(k|m|lakh|lpa|l\b)?", text, re.I):
        raw, unit = match.group(1), (match.group(2) or "").lower()
        digits = raw.replace(",", "")
        try:
            if unit == "k":
                found.add(round(float(digits) * 1_000))
            elif unit == "m":
                found.add(round(float(digits) * 1_000_000))
            elif unit in {"lakh", "lpa", "l"}:
                found.add(round(float(digits) * 100_000))
            else:
                found.add(int(float(digits)) if "." in digits else int(digits))
                found.add(int(raw.replace(",", "").replace(".", "")))  # 120.000 (EU)
        except ValueError:
            continue
    return found


def _salary(
    result: EnrichmentResult, posting: RawPosting, source: str
) -> tuple[int | None, int | None, str | None]:
    if posting.pay is not None:
        # Greenhouse gives no interval: a range topping out under 1,000 is hourly, not yearly.
        if posting.pay.max < MIN_YEARLY:
            return None, None, None
        return posting.pay.min, posting.pay.max, posting.pay.currency
    low, high = result.salary_min, result.salary_max
    currency = (result.salary_currency or "").upper()
    if low is None and high is None:
        return None, None, None
    if not re.fullmatch(r"[A-Z]{3}", currency) or result.salary_period not in {"year", "month"}:
        return None, None, None
    if not _quoted(result.salary_evidence, source):
        return None, None, None
    written = _numbers(result.salary_evidence or "")
    if any(v is not None and v not in written for v in (low, high)):
        return None, None, None
    factor = 12 if result.salary_period == "month" else 1
    low = low * factor if low is not None else None
    high = high * factor if high is not None else None
    if low is not None and high is not None and low > high:
        low, high = high, low
    if (high or low or 0) < MIN_YEARLY:
        return None, None, None
    return low, high, currency


_COUNTRY_FIX = {"UK": "GB", "EL": "GR"}


def _countries(codes: list[str]) -> list[str]:
    out: list[str] = []
    for code in codes:
        code = _COUNTRY_FIX.get(code.strip().upper(), code.strip().upper())
        if re.fullmatch(r"[A-Z]{2}", code) and code not in out:
            out.append(code)
    return out[:12]


def _skills(skills: list[str]) -> list[str]:
    out: list[str] = []
    for skill in skills:
        skill = skill.strip()
        if 1 < len(skill) <= 60 and skill.lower() not in {s.lower() for s in out}:
            out.append(skill)
    return out[:MAX_SKILLS]


def apply_result(result: EnrichmentResult, posting: RawPosting, company: CompanyData) -> JobData:
    """Map the model's answer to ``JobData``, dropping anything the posting does not support."""
    source = "\n".join([posting.title, " ".join(posting.locations), posting.description])
    salary_min, salary_max, currency = _salary(result, posting, source)
    locations = [loc.strip() for loc in result.locations if loc.strip()][:12] or posting.locations
    return JobData(
        company=company,
        source=posting.source,
        board_token=posting.board_token,
        external_id=posting.external_id,
        url=posting.url,
        title=posting.title,
        description=posting.description,
        locations=locations,
        country_codes=_countries(result.country_codes),
        work_mode=_work_mode(result, posting, source),
        seniority=result.seniority,
        employment_type=result.employment_type,
        role_type=result.role_type,
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=currency,
        industry=result.industry or company.industry,
        skills=_skills(result.skills),
        summary=result.summary.strip() or None,
        posted_at=posting.posted_at,
    )


async def enrich_posting(posting: RawPosting, company: CompanyData) -> JobData:
    """Turn ``posting`` into a ``JobData`` with one ``fast``-tier structured call.

    ``company`` is the company the board belongs to (name, domain, and the
    industry from the seed list when known). Fields the posting does not state
    are left unknown. Raises ``app.llm.LlmError`` / ``StructuredOutputError``
    when the call fails.
    """
    result = await llm.structured(
        build_messages(posting, company),
        EnrichmentResult,
        purpose=PURPOSE,
        model="fast",
        prompt_version=PROMPT_VERSION,
        max_output_tokens=1200,
        reasoning_effort=REASONING_EFFORT,
    )
    return apply_result(result, posting, company)
