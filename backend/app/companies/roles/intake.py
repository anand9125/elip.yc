"""Free text to a structured role: one ``fast``-tier structured call, then code checks.

Unknown stays unknown. The code drops what the text does not support: a
salary whose quoted words are not in the text, country codes that are not
codes, skills past fifteen.
"""

from __future__ import annotations

import re
from pathlib import Path

from app import llm
from app.companies.roles.schemas import RoleFields, RoleIntake
from app.llm import Message, prompts

PURPOSE = "companies.role_intake"
PROMPT_NAME = "role_intake"
PROMPT_ROOT = Path(__file__).resolve().parents[1]  # app/companies -> prompts in roles/
MIN_YEARLY = 1000
MAX_TEXT = 16000
_COUNTRY_FIX = {"UK": "GB", "EL": "GR"}


def load_prompt(version: int | None = None) -> prompts.Prompt:
    return prompts.load("roles", PROMPT_NAME, version, root=PROMPT_ROOT)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _countries(codes: list[str]) -> list[str]:
    out: list[str] = []
    for raw in codes:
        code = _COUNTRY_FIX.get(raw.strip().upper(), raw.strip().upper())
        if re.fullmatch(r"[A-Z]{2}", code) and code not in out:
            out.append(code)
    return out[:12]


def _skills(skills: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for skill in skills:
        name = skill.strip()
        if name and len(name) <= 60 and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
    return out[:15]


def _salary(result: RoleIntake, text: str) -> tuple[int | None, int | None, str | None]:
    low, high = result.salary_min, result.salary_max
    currency = (result.salary_currency or "").strip().upper()
    quote = (result.salary_quote or "").strip()
    if low is None and high is None:
        return None, None, None
    if not re.fullmatch(r"[A-Z]{3}", currency) or not re.search(r"\d", quote):
        return None, None, None
    if _norm(quote) not in _norm(text):
        return None, None, None  # pay the text does not state is a guess
    if low is not None and high is not None and low > high:
        low, high = high, low
    if (high or low or 0) < MIN_YEARLY:
        return None, None, None
    return low, high, currency


def apply_intake(result: RoleIntake, text: str) -> RoleFields:
    low, high, currency = _salary(result, text)
    title = (result.title or "").strip() or None
    summary = (result.summary or "").strip() or None
    return RoleFields(
        title=title[:300] if title else None,
        seniority=result.seniority,
        work_mode=result.work_mode,
        employment_type=result.employment_type,
        locations=[loc.strip() for loc in result.locations if loc.strip()][:12],
        country_codes=_countries(result.country_codes),
        salary_min=low,
        salary_max=high,
        salary_currency=currency,
        role_type=result.role_type,
        industry=result.industry,
        skills=_skills(result.skills),
        summary=summary,
    )


def build_messages(text: str) -> list[Message]:
    return [
        {"role": "system", "content": load_prompt().text},
        {"role": "user", "content": f"ROLE DESCRIPTION:\n{text[:MAX_TEXT]}"},
    ]


async def structure_role(text: str) -> RoleFields:
    """Turn a role description into ``RoleFields``. Raises ``app.llm.LlmError`` or
    ``StructuredOutputError`` when the call fails."""
    result = await llm.structured(
        build_messages(text),
        RoleIntake,
        purpose=PURPOSE,
        model="fast",
        prompt_version=load_prompt().version_tag,
        max_output_tokens=1500,
    )
    return apply_intake(result, text)
