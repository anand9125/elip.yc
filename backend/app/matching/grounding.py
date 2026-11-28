"""Grounding: every reason cites the profile or a stated preference, every gap cites the job.

The judge returns each reason and gap with a short verbatim quote and where
it comes from. Here, in code, the quote must actually appear in that source
(after folding case, accents, quotes and whitespace). What fails is dropped
and logged. What passes is stored as one string with the citation at the end::

    Built payment ledgers in Go [profile: "rebuild of the merchant settlement ledger in Go"]

:func:`parse_cited` reads that back, so a stored match can be re-checked at
any time (:func:`check_stored`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.contracts import (
    CompanyProfileView,
    JobData,
    LocationValue,
    PreferenceData,
    ProfileData,
    SalaryValue,
)
from app.matching.dealbreakers import fold

logger = logging.getLogger(__name__)

MIN_QUOTE_CHARS = 3


class SourceKind(StrEnum):
    PROFILE = "profile"
    PREFERENCE = "preference"
    JOB = "job"


REASON_SOURCES = (SourceKind.PROFILE, SourceKind.PREFERENCE)
GAP_SOURCES = (SourceKind.JOB,)

_CITED = re.compile(
    r'^(?P<claim>.*\S)\s+\[(?P<source>profile|preference|job): "(?P<quote>.*)"\]$', re.S
)
_PUNCT = re.compile(r"[\"'`“”‘’«»()\[\]{}*_]")
_DASH = re.compile(r"[‐-―−]")


def normalize(text: str) -> str:
    text = _DASH.sub("-", text)
    text = _PUNCT.sub("", text)
    text = text.replace("…", " ").replace("...", " ")
    return fold(text)


@dataclass(frozen=True)
class Cited:
    claim: str
    source: SourceKind
    quote: str

    def render(self) -> str:
        quote = self.quote.replace('"', "'").strip()
        return f'{self.claim.strip()} [{self.source.value}: "{quote}"]'


def parse_cited(text: str) -> Cited | None:
    match = _CITED.match(text.strip())
    if match is None:
        return None
    return Cited(match["claim"], SourceKind(match["source"]), match["quote"])


# ------------------------------------------------------------ source texts


def profile_text(profile: ProfileData | CompanyProfileView) -> str:
    parts: list[str | None] = [
        profile.headline,
        profile.summary,
        profile.current_title,
        profile.current_company,
        profile.location,
        profile.work_authorization,
        f"{profile.years_experience:g} years" if profile.years_experience is not None else None,
        profile.seniority.value if profile.seniority else None,
    ]
    for exp in profile.experiences:
        parts.append(f"{exp.title} at {exp.company}")
        parts.append(exp.location)
        parts.extend(exp.bullets)
    for edu in profile.education:
        parts.extend([edu.institution, edu.degree, edu.field])
    parts.extend(skill.name for skill in profile.skills)
    return "\n".join(p for p in parts if p)


def preference_text(preferences: Sequence[PreferenceData]) -> str:
    parts: list[str] = []
    for pref in preferences:
        parts.append(pref.statement)
        value = pref.value
        if isinstance(value, list):
            parts.append(", ".join(value))
        elif isinstance(value, LocationValue):
            parts.append(", ".join([*value.countries, *value.cities]))
        elif isinstance(value, SalaryValue):
            parts.append(f"{value.currency} {value.amount}")
        else:
            parts.append(str(value))
    return "\n".join(parts)


def job_text(job: JobData) -> str:
    parts: list[str | None] = [
        job.title,
        job.company.name,
        ", ".join(job.locations),
        job.summary,
        job.description,
        ", ".join(job.skills),
    ]
    return "\n".join(p for p in parts if p)


@dataclass
class Sources:
    """The folded texts quotes are checked against."""

    profile: str
    preference: str
    job: str

    @classmethod
    def build(
        cls,
        profile: ProfileData | CompanyProfileView,
        preferences: Sequence[PreferenceData],
        job: JobData,
    ) -> Sources:
        return cls(
            normalize(profile_text(profile)),
            normalize(preference_text(preferences)),
            normalize(job_text(job)),
        )

    def text(self, kind: SourceKind) -> str:
        return {"profile": self.profile, "preference": self.preference, "job": self.job}[kind]


# ------------------------------------------------------------------ checks


def quote_found(quote: str, source: str) -> bool:
    needle = normalize(quote)
    return len(needle) >= MIN_QUOTE_CHARS and needle in source


def verify(item: Cited, sources: Sources, allowed: Sequence[SourceKind]) -> str | None:
    """None when grounded; otherwise why not."""
    if item.source not in allowed:
        return f"cites the {item.source.value}, but must cite {' or '.join(allowed)}"
    if not item.claim.strip():
        return "empty claim"
    if not quote_found(item.quote, sources.text(item.source)):
        return f"quote not found in the {item.source.value}"
    return None


def keep_grounded(
    items: Sequence[Cited], sources: Sources, allowed: Sequence[SourceKind], *, what: str
) -> tuple[list[Cited], list[tuple[Cited, str]]]:
    kept: list[Cited] = []
    dropped: list[tuple[Cited, str]] = []
    for item in items:
        problem = verify(item, sources, allowed)
        if problem is None:
            kept.append(item)
        else:
            dropped.append((item, problem))
            logger.info(
                "dropped ungrounded %s",
                what,
                extra={"claim": item.claim, "quote": item.quote, "problem": problem},
            )
    return kept, dropped


def check_stored(
    reasons: Sequence[str],
    gaps: Sequence[str],
    profile: ProfileData | CompanyProfileView,
    preferences: Sequence[PreferenceData],
    job: JobData,
) -> list[str]:
    """Every problem with a stored match's reasons and gaps; empty means all grounded."""
    sources = Sources.build(profile, preferences, job)
    problems = []
    for label, texts, allowed in (
        ("reason", reasons, REASON_SOURCES),
        ("gap", gaps, GAP_SOURCES),
    ):
        for text in texts:
            cited = parse_cited(text)
            if cited is None:
                problems.append(f"{label} has no citation: {text}")
                continue
            problem = verify(cited, sources, allowed)
            if problem:
                problems.append(f"{label} {problem}: {text}")
    return problems
