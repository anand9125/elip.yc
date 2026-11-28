"""The judge: one person, their rules and one job in; a grounded ``JudgeVerdict`` out.

``judge_pair`` is the eval target for the ``match`` suite (decision B22)::

    verdict = await judge_pair(profile, preferences, job)

It makes one ``smart``-tier structured call (purpose ``match.judge``), then,
in code:

1. drops every reason whose quote is not in the profile or the preferences,
   and every gap whose quote is not in the job (logged);
2. adds a ``to_check`` line for each dealbreaker the job's data cannot settle;
3. overrides a ``kept`` verdict to ``ruled_out`` when the job breaks a
   dealbreaker that can be checked in code;
4. overrides a ``kept`` verdict to ``ruled_out`` when the person clearly
   cannot work from where the job is (B25, B47, :mod:`app.matching.reach`), and
   adds the location question to ``to_check`` when the data cannot settle it;
5. lowers ``strong_fit`` to ``fit`` when the job data clearly breaks one of
   the person's strong preferences (weight ``STRONG_PREFERENCE`` or more):
   the prompt's own definition of strong fit, checked in code (L2).

So a kept verdict from ``judge_pair`` never breaks a checkable dealbreaker or
B25, and every reason and gap it returns carries a verified citation.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cache
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from app import llm
from app.contracts import (
    CompanyProfileView,
    JobData,
    JudgeVerdict,
    LocationValue,
    MatchLabel,
    MatchStatus,
    PreferenceData,
    PreferenceKind,
    ProfileData,
    SalaryValue,
)
from app.llm import prompts
from app.matching import dealbreakers as rules
from app.matching import reach
from app.matching.grounding import (
    GAP_SOURCES,
    REASON_SOURCES,
    Cited,
    SourceKind,
    Sources,
    keep_grounded,
    profile_text,
)

logger = logging.getLogger(__name__)

PURPOSE = "match.judge"
PROMPT_NAME = "judge"
PROMPT_VERSION = "judge.v6"
MAX_DESCRIPTION_CHARS = 5000
REASONING_EFFORT = "low"


@cache
def load_prompt(version: str = PROMPT_VERSION) -> str:
    """The judge's system prompt, through the registry (``app.llm.prompts``)."""
    name, _, number = version.partition(".")
    return prompts.load("matching", name, int(number.removeprefix("v"))).text


# ------------------------------------------------------- what the model returns


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CitedReason(_Strict):
    claim: str
    source: Literal["profile", "preference"]
    quote: str


class CitedGap(_Strict):
    claim: str
    quote: str


class JudgeOutput(_Strict):
    """The model's raw answer. Turned into a ``JudgeVerdict`` after grounding."""

    status: MatchStatus
    label: MatchLabel | None
    headline_reason: str
    reasons: list[CitedReason]
    gaps: list[CitedGap]
    to_check: list[str]
    appeal: str | None
    ruled_out_reason: str | None
    broken_rule: int | None  # 1-based number of the rule the job breaks

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.status is MatchStatus.KEPT and self.label is None:
            raise ValueError("a kept verdict needs a label")
        if self.status is MatchStatus.RULED_OUT and not self.ruled_out_reason:
            raise ValueError("a ruled_out verdict needs a ruled_out_reason")
        return self


# ---------------------------------------------------------------- the result


@dataclass
class JudgeResult:
    verdict: JudgeVerdict
    broken: PreferenceData | None = None  # the dealbreaker that ruled it out, when known
    overridden: bool = False  # the code overrode a kept verdict
    stepped_down: bool = False  # strong_fit lowered to fit (L2), see ``unmet_strong``
    unmet: PreferenceData | None = None  # the strong preference the job breaks
    dropped: list[tuple[Cited, str]] = field(default_factory=list)
    raw: JudgeOutput | None = None


# ------------------------------------------------------------------ rendering


def _value_text(pref: PreferenceData) -> str:
    value = pref.value
    if isinstance(value, list):
        shown = ", ".join(value)
    elif isinstance(value, LocationValue):
        shown = ", ".join([*value.countries, *value.cities])
    elif isinstance(value, SalaryValue):
        shown = f"{value.currency} {value.amount:,} a year"
    else:
        shown = str(value)
    return f"{pref.dimension.value} {pref.operator.value} {shown}"


def render_preferences(preferences: Sequence[PreferenceData]) -> str:
    if not preferences:
        return "(none stated)"
    lines = []
    for number, pref in enumerate(preferences, start=1):
        kind = (
            "DEALBREAKER"
            if pref.kind is PreferenceKind.DEALBREAKER
            else (f"preference, weight {pref.weight:g}")
        )
        lines.append(f'{number}. [{kind}] {_value_text(pref)} — "{pref.statement}"')
    return "\n".join(lines)


def render_job(job: JobData) -> str:
    facts = {
        "Title": job.title,
        "Company": job.company.name,
        "Company industry": rules.job_industry(job),
        "Company size": job.company.size,
        "Locations": ", ".join(job.locations) or None,
        "Countries": ", ".join(job.country_codes) or None,
        "Work mode": job.work_mode,
        "Seniority": job.seniority,
        "Role type": job.role_type,
        "Employment type": job.employment_type,
        "Salary": (
            f"{job.salary_currency} {job.salary_min} to {job.salary_max}"
            if job.salary_min is not None or job.salary_max is not None
            else None
        ),
        "Skills": ", ".join(job.skills) or None,
    }
    head = "\n".join(f"{key}: {value}" for key, value in facts.items() if value)
    description = job.description
    if len(description) > MAX_DESCRIPTION_CHARS:
        description = description[:MAX_DESCRIPTION_CHARS] + "\n[description cut here]"
    return f"{head}\n\nPosting:\n{description}"


def build_messages(
    profile: ProfileData | CompanyProfileView,
    preferences: Sequence[PreferenceData],
    job: JobData,
    unknown: Sequence[str],
    location: str | None = None,
) -> list[llm.Message]:
    unsettled = "\n".join(f"- {line}" for line in unknown) or "(nothing)"
    if location is None:
        place = reach.place_of(profile, preferences)
        location = reach.describe(place, reach.check(place, job), job)
    checked = "\n".join(f"- {line}" for line in rules.checked_rules(preferences, job)) or "(none)"
    user = (
        f"## Profile (source `profile`)\n{profile_text(profile)}\n\n"
        f"## Rules (source `preference`)\n{render_preferences(preferences)}\n\n"
        f"## Location check\n{location}\n\n"
        f"## Rules checked against the job data\n{checked}\n\n"
        f"## Not settled by the job data\n{unsettled}\n\n"
        f"## Job (source `job`)\n{render_job(job)}"
    )
    return [
        {"role": "system", "content": load_prompt()},
        {"role": "user", "content": user},
    ]


# --------------------------------------------------------------------- judge


def _dedupe(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for item in items:
        key = rules.fold(item)
        if item and key not in seen:
            seen.add(key)
            out.append(item)
    return out


_TOPICS = {
    "work mode": ("work mode", "remote", "hybrid", "office", "on site", "onsite"),
    "city": ("city", "based in", "where"),
}


def _covers(lines: Sequence[str], new: str) -> bool:
    """True when a to_check line already asks the same question (one work-mode line, not three)."""
    folded = rules.fold(new)
    for words in _TOPICS.values():
        if any(w in folded for w in words) and any(
            any(w in rules.fold(line) for w in words) for line in lines
        ):
            return True
    return False


def _article(role: str) -> str:
    word = role.replace("_", " ")
    return f"an {word}" if word[0] in "aeiou" else f"a {word}"


# A preference this strong, clearly broken by the job's data, rules out strong_fit.
# 0.6 on the P2-S10 dev subset: 5 of 7 over-rated fits caught, no strong fit lost;
# at 0.7 only 1 of 7.
STRONG_PREFERENCE = 0.6


def unmet_strong(preferences: Sequence[PreferenceData], job: JobData) -> PreferenceData | None:
    """The first strong preference (not a dealbreaker) that the job's data clearly breaks."""
    for pref in preferences:
        if (
            pref.kind is PreferenceKind.PREFERENCE
            and pref.weight >= STRONG_PREFERENCE
            and rules.evaluate(pref, job) is rules.Outcome.BREAKS
        ):
            return pref
    return None


def finish(
    raw: JudgeOutput,
    profile: ProfileData | CompanyProfileView,
    preferences: Sequence[PreferenceData],
    job: JobData,
    unknown: Sequence[str],
) -> JudgeResult:
    """Grounding and the dealbreaker override, applied to the model's answer."""
    sources = Sources.build(profile, preferences, job)
    reasons, dropped_r = keep_grounded(
        [Cited(r.claim, SourceKind(r.source), r.quote) for r in raw.reasons],
        sources,
        REASON_SOURCES,
        what="reason",
    )
    gaps, dropped_g = keep_grounded(
        [Cited(g.claim, SourceKind.JOB, g.quote) for g in raw.gaps],
        sources,
        GAP_SOURCES,
        what="gap",
    )
    to_check = _dedupe([*unknown, *raw.to_check])

    broken: PreferenceData | None = None
    overridden = False
    status, label = raw.status, raw.label
    ruled_reason = raw.ruled_out_reason
    if status is MatchStatus.RULED_OUT and raw.broken_rule is not None:
        index = raw.broken_rule - 1
        if 0 <= index < len(preferences):
            candidate = preferences[index]
            if candidate.kind is PreferenceKind.DEALBREAKER:
                broken = candidate

    hit = rules.breaks_any(preferences, job)
    if hit is not None and status is MatchStatus.KEPT:
        _, broken = hit
        status, label, overridden = MatchStatus.RULED_OUT, None, True
        ruled_reason = rules.ruled_out_reason(broken, job)
        logger.warning(
            "judge kept a job that breaks a dealbreaker; overridden",
            extra={"job": job.title, "rule": broken.statement},
        )
    elif hit is not None and broken is None:
        _, broken = hit

    where = reach.check_pair(profile, preferences, job)
    if where.blocks and status is MatchStatus.KEPT:
        status, label, overridden = MatchStatus.RULED_OUT, None, True
        ruled_reason = where.reason
        logger.warning(
            "judge kept a job the person cannot work from (B25); overridden",
            extra={"job": job.title, "reason": where.reason},
        )
    # A function the person said they do not want is never kept, not even as a
    # stretch (P2-S8; Kabir: "keep leading engineering teams, not operations").
    unwanted = rules.excluded_functions(preferences)
    if status is MatchStatus.KEPT and job.role_type is not None and job.role_type.value in unwanted:
        said = unwanted[job.role_type.value]
        status, label, overridden = MatchStatus.RULED_OUT, None, True
        ruled_reason = f'{_article(job.role_type.value)} role, and you said: "{said.statement}"'
        logger.info(
            "judge kept a function the person ruled out; overridden",
            extra={"job": job.title, "rule": said.statement},
        )
    # Strong fit needs every strong preference met or unknown (L2, P2-S10's
    # over-rating): when the job data clearly breaks one, it is a fit at most.
    stepped_down = False
    unmet = unmet_strong(preferences, job)
    if status is MatchStatus.KEPT and label is MatchLabel.STRONG_FIT and unmet is not None:
        label, stepped_down = MatchLabel.FIT, True
        logger.info(
            "strong_fit stepped down: a strong preference is unmet",
            extra={"job": job.title, "rule": unmet.statement},
        )
    if where.to_check and status is MatchStatus.KEPT and not _covers(to_check, where.to_check):
        to_check = _dedupe([*to_check, where.to_check])

    verdict = JudgeVerdict(
        status=status,
        label=label if status is MatchStatus.KEPT else None,
        headline_reason=(
            f"Ruled out: {ruled_reason}" if overridden and ruled_reason else raw.headline_reason
        ),
        reasons=[c.render() for c in reasons],
        gaps=[c.render() for c in gaps],
        to_check=to_check,
        appeal=raw.appeal if status is MatchStatus.KEPT else None,
        ruled_out_reason=ruled_reason if status is MatchStatus.RULED_OUT else None,
    )
    return JudgeResult(
        verdict=verdict,
        broken=broken,
        overridden=overridden,
        stepped_down=stepped_down,
        unmet=unmet if stepped_down else None,
        dropped=[*dropped_r, *dropped_g],
        raw=raw,
    )


async def judge_pair_detailed(
    profile: ProfileData | CompanyProfileView,
    preferences: Sequence[PreferenceData],
    job: JobData,
) -> JudgeResult:
    unknown = rules.unknown_checks(preferences, job)
    raw = await llm.structured(
        build_messages(profile, preferences, job, unknown),
        JudgeOutput,
        purpose=PURPOSE,
        model=llm.ModelTier.SMART,
        prompt_version=PROMPT_VERSION,
        reasoning_effort=REASONING_EFFORT,
    )
    return finish(raw, profile, preferences, job, unknown)


async def judge_pair(
    profile: ProfileData | CompanyProfileView,
    preferences: Sequence[PreferenceData],
    job: JobData,
) -> JudgeVerdict:
    """Judge one person against one job.

    ``profile`` is the person (``ProfileData`` or ``ProfileRecord``, or a
    ``CompanyProfileView`` on the company side); ``preferences`` are their
    active rules, dealbreakers and preferences, in any order; ``job`` is a
    ``JobData`` or ``JobRecord``. Returns a ``JudgeVerdict`` whose reasons and
    gaps each end in a verified citation (``claim [source: "quote"]``).
    Raises ``app.llm.StructuredOutputError`` or ``LlmError`` when the model
    call fails.
    """
    return (await judge_pair_detailed(profile, preferences, job)).verdict
