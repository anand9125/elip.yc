"""Stage 3: a cheap, explainable score. No LLM.

Eight parts, each in [0, 1], each kept on the result so a ranking can be
explained line by line:

* ``function``: 1 when the job's role type is the person's function (from
  their role-type rules, else their current title), 0.5 when either is
  unknown, 0 otherwise (L2: without it, a frontend engineer's top 30 held
  as many customer-success and sales jobs as engineering ones);
* ``similarity``: the search score (vector similarity when the search gives
  one, else the rank within the retrieved list);
* ``title``: how many words of the job title appear in the person's own
  titles and headline (the cheapest strong signal of "same profession");
* ``skills``: how many of the person's skills the job names;
* ``place``: from the B25 check (:mod:`app.matching.reach`): 1 in the
  person's city or remote in their country, 0.9 elsewhere in a country their
  rules accept, 0.6 when the data cannot say, 0.2 for another city of their
  country with no work mode, 0 when they cannot work from there;
* ``preferences``: the weighted share of soft preferences the job meets
  (unknown counts half);
* ``seniority``: 1 at the same level, falling by a third per step;
* ``recency``: halves every 30 days since the job was posted or first seen.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.contracts import (
    SENIORITY_RANK,
    CompanyProfileView,
    JobRecord,
    PreferenceData,
    PreferenceDimension,
    PreferenceOperator,
    ProfileData,
    RoleType,
    Seniority,
    WorkMode,
)
from app.matching import reach
from app.matching.dealbreakers import fold, soft_overlap

WEIGHTS = {
    "function": 0.15,
    "similarity": 0.10,
    "title": 0.20,
    "skills": 0.15,
    "place": 0.15,
    "preferences": 0.10,
    "seniority": 0.10,
    "recency": 0.05,
}

# Words in a person's title that name their function. Phrases are tried first.
_FUNCTION_WORDS: list[tuple[RoleType, tuple[str, ...]]] = [
    (RoleType.ENGINEERING, ("engineering manager", "head of engineering", "vp engineering")),
    (RoleType.PRODUCT, ("product manager", "product owner", "head of product", "product lead")),
    (RoleType.DESIGN, ("product designer", "ux", "ui", "designer", "design")),
    (
        RoleType.CUSTOMER_SUCCESS,
        (
            "customer success",
            "customer support",
            "support",
            "customer experience",
            "account manager",
        ),
    ),
    (
        RoleType.DATA,
        (
            "data analyst",
            "data scientist",
            "analytics",
            "data engineer",
            "business intelligence",
            "analyst",
        ),
    ),
    (RoleType.SALES, ("account executive", "sales", "business development", "bdr", "sdr")),
    (RoleType.MARKETING, ("marketing", "growth", "brand", "seo", "content")),
    (RoleType.OPERATIONS, ("operations", "fulfillment", "fulfilment", "logistics", "supply chain")),
    (RoleType.PEOPLE, ("recruiter", "recruiting", "talent", "people partner", "hr")),
    (RoleType.FINANCE, ("finance", "accountant", "accounting", "controller")),
    (RoleType.LEGAL, ("legal", "counsel", "lawyer", "paralegal")),
    (RoleType.RESEARCH, ("researcher", "research scientist")),
    (
        RoleType.ENGINEERING,
        (
            "engineer",
            "developer",
            "programmer",
            "sre",
            "devops",
            "software",
            "frontend",
            "backend",
            "full stack",
            "mobile",
        ),
    ),
]
TITLE_NOISE = {
    "senior",
    "sr",
    "junior",
    "jr",
    "lead",
    "staff",
    "principal",
    "head",
    "of",
    "and",
    "the",
    "i",
    "ii",
    "iii",
    "iv",
    "at",
    "for",
    "in",
    "a",
    "an",
    "to",
    "with",
    "associate",
    "intern",
    "internship",
    "remote",
    "hybrid",
    "f",
    "m",
    "d",
    "w",
    "x",
    "all",
    "genders",
}
RECENCY_HALF_LIFE_DAYS = 30.0
SKILLS_FOR_FULL_MARKS = 5


@dataclass
class Scored:
    score: float
    parts: dict[str, float] = field(default_factory=dict)


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9+#.]+", " ", fold(text)) + " "


def _title_words(text: str) -> set[str]:
    return {w for w in _words(text).split() if len(w) > 1 and w not in TITLE_NOISE}


def title_overlap(person_titles: Sequence[str], job_title: str) -> float:
    job_words = _title_words(job_title)
    if not job_words:
        return 0.5
    mine: set[str] = set()
    for title in person_titles:
        mine |= _title_words(title)
    return min(1.0, len(job_words & mine) / min(2, len(job_words)))


def place_fit(country: str | None, job: JobRecord) -> float:
    countries = {c.upper() for c in job.country_codes}
    if country is None:
        return 0.5
    if country.upper() in countries:
        return 1.0
    if job.work_mode is WorkMode.REMOTE and not countries:
        return 0.8
    if not countries:
        return 0.5
    return 0.0


def place_score(result: reach.ReachResult) -> float:
    if result.reach is reach.Reach.YES:
        return 1.0 if result.same_city or result.to_check is None else 0.9
    return {reach.Reach.UNCLEAR: 0.6, reach.Reach.UNLIKELY: 0.2}.get(result.reach, 0.0)


def skill_overlap(skills: Sequence[str], job_text: str) -> float:
    if not skills:
        return 0.0
    haystack = _words(job_text)
    found = sum(1 for skill in skills if _words(skill) in haystack)
    return min(1.0, found / min(SKILLS_FOR_FULL_MARKS, len(skills)))


def seniority_fit(person: Seniority | None, job: Seniority | None) -> float:
    if person is None or job is None:
        return 0.5
    distance = abs(SENIORITY_RANK[person] - SENIORITY_RANK[job])
    return max(0.0, 1.0 - distance / 3)


def recency(seen: datetime | None, now: datetime | None = None) -> float:
    if seen is None:
        return 0.5
    now = now or datetime.now(UTC)
    days = max(0.0, (now - seen).total_seconds() / 86400)
    return math.pow(0.5, days / RECENCY_HALF_LIFE_DAYS)


def function_of_title(title: str) -> RoleType | None:
    words = _words(title)
    for role, phrases in _FUNCTION_WORDS:
        if any(f" {p} " in words for p in phrases):
            return role
    return None


def person_functions(
    profile: ProfileData | CompanyProfileView, preferences: Sequence[PreferenceData]
) -> set[RoleType]:
    """The functions this person works in or asked for (empty when unknown)."""
    wanted: set[RoleType] = set()
    for pref in preferences:
        if (
            pref.dimension is PreferenceDimension.ROLE_TYPE
            and pref.operator is PreferenceOperator.IN
            and isinstance(pref.value, list)
        ):
            wanted |= {RoleType(v) for v in pref.value if v in RoleType._value2member_map_}
    if wanted:
        return wanted
    for title in (getattr(profile, "current_title", None), getattr(profile, "headline", None)):
        role = function_of_title(title or "")
        if role is not None:
            return {role}
    return set()


def function_fit(functions: set[RoleType], job: JobRecord) -> float:
    if not functions or job.role_type is None:
        return 0.5
    return 1.0 if job.role_type in functions else 0.0


def combine(parts: dict[str, float]) -> Scored:
    total = sum(WEIGHTS[name] * value for name, value in parts.items())
    return Scored(round(total, 6), {k: round(v, 4) for k, v in parts.items()})


def score_job(
    *,
    similarity: float,
    profile: ProfileData | CompanyProfileView,
    preferences: Sequence[PreferenceData],
    job: JobRecord,
    now: datetime | None = None,
) -> Scored:
    job_words = " ".join([job.title, " ".join(job.skills), job.summary or "", job.description])
    titles = [profile.headline or "", profile.current_title or ""]
    titles.extend(exp.title for exp in profile.experiences)
    return combine(
        {
            "function": function_fit(person_functions(profile, preferences), job),
            "similarity": max(0.0, min(1.0, similarity)),
            "title": title_overlap(titles, job.title),
            "place": place_score(reach.check_pair(profile, preferences, job)),
            "skills": skill_overlap([s.name for s in profile.skills], job_words),
            "preferences": soft_overlap(preferences, job),
            "seniority": seniority_fit(profile.seniority, job.seniority),
            "recency": recency(job.posted_at or job.first_seen, now),
        }
    )


def similarity_from_rank(rank: int, total: int) -> float:
    """1 for the first hit, falling linearly to near 0 for the last."""
    return 1.0 - rank / max(total, 1)
