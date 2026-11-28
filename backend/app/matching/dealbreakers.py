"""Dealbreakers: compiled to search filters, and checked against one job in code.

Two views of the same rule, kept side by side so they cannot drift:

* :func:`compile_dealbreakers` turns the active dealbreakers into a
  :class:`JobSearchFilters` for stage 1 (SQL, over every open job).
* :func:`evaluate` checks one rule against one job and says ``passes``,
  ``breaks`` or ``unknown``. The funnel uses it to sample what a rule removed,
  to flag unknowns for the judge, and as the final guard: a kept match that
  ``breaks`` a dealbreaker is overridden to ``ruled_out`` whatever the judge
  said, so no kept match can ever break one.

``other`` (free text) rules cannot be compiled or checked in code; the judge
enforces them.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from app.contracts import (
    COMPANY_SIZE_RANK,
    SENIORITY_RANK,
    CompanySize,
    Industry,
    JobData,
    JobSearchFilters,
    LocationValue,
    PreferenceData,
    PreferenceDimension,
    PreferenceKind,
    PreferenceOperator,
    RoleType,
    SalaryValue,
    Seniority,
    WorkMode,
)


class Outcome(StrEnum):
    PASSES = "passes"
    BREAKS = "breaks"
    UNKNOWN = "unknown"


@dataclass
class CompiledDealbreakers:
    """Stage-1 filters plus what could not be turned into them."""

    filters: JobSearchFilters
    compiled: list[PreferenceData] = field(default_factory=list)
    judge_only: list[PreferenceData] = field(default_factory=list)  # `other`: the judge enforces
    rejected: list[tuple[PreferenceData, str]] = field(default_factory=list)


# ---------------------------------------------------------------- helpers


def fold(text: str) -> str:
    """Lower case, accents removed, whitespace collapsed: "São  Paulo" -> "sao paulo"."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.casefold().split())


def _human(value: str) -> str:
    return {"onsite": "on site", "customer_success": "customer success"}.get(
        value, value.replace("_", " ")
    )


def job_industry(job: JobData) -> Industry | None:
    return job.industry or job.company.industry


def job_company_size(job: JobData) -> CompanySize | None:
    return job.company.size


def _list_value(pref: PreferenceData) -> list[str]:
    return list(pref.value) if isinstance(pref.value, list) else []


def allowed_seniorities(pref: PreferenceData) -> list[Seniority]:
    """The seniority values a seniority rule allows, as a list."""
    if pref.operator in (PreferenceOperator.IN, PreferenceOperator.NOT_IN):
        chosen = {Seniority(v) for v in _list_value(pref)}
        if pref.operator is PreferenceOperator.IN:
            return [s for s in Seniority if s in chosen]
        return [s for s in Seniority if s not in chosen]
    pivot = SENIORITY_RANK[Seniority(str(pref.value))]
    if pref.operator is PreferenceOperator.GTE:
        return [s for s in Seniority if SENIORITY_RANK[s] >= pivot]
    return [s for s in Seniority if SENIORITY_RANK[s] <= pivot]


def _intersect[T](current: list[T], new: Iterable[T]) -> list[T]:
    new_list = list(new)
    if not current:
        return new_list
    return [item for item in current if item in new_list]


def _union[T](current: list[T], new: Iterable[T]) -> list[T]:
    out = list(current)
    for item in new:
        if item not in out:
            out.append(item)
    return out


# --------------------------------------------------------------- compiler


def compile_dealbreakers(
    preferences: Sequence[PreferenceData],
    *,
    blocked_domains: Sequence[str] = (),
) -> CompiledDealbreakers:
    """Active dealbreakers -> ``JobSearchFilters``.

    Several rules on one field combine as "all must hold": include lists
    intersect, exclude lists add up. Every dimension/operator pair the
    contract allows is handled; anything else is rejected with a reason
    (which the contract's validator should already prevent). Unknown job
    values pass (``include_unknown=True``); :func:`evaluate` flags them.
    """
    f = JobSearchFilters(
        exclude_company_domains=sorted({d.lower() for d in blocked_domains if d}),
        include_unknown=True,
    )
    out = CompiledDealbreakers(filters=f)
    for pref in preferences:
        if pref.kind is not PreferenceKind.DEALBREAKER:
            continue
        reason = _apply(f, pref)
        if reason is None:
            out.compiled.append(pref)
        elif reason == "judge":
            out.judge_only.append(pref)
        else:
            out.rejected.append((pref, reason))
    return out


def _apply(f: JobSearchFilters, pref: PreferenceData) -> str | None:
    """Add one rule to ``f``. Returns None when done, "judge", or a rejection reason."""
    dim, op = pref.dimension, pref.operator
    include = op is PreferenceOperator.IN
    exclude = op is PreferenceOperator.NOT_IN

    if dim is PreferenceDimension.OTHER:
        return "judge"

    if dim is PreferenceDimension.INDUSTRY and (include or exclude):
        values = [Industry(v) for v in _list_value(pref)]
        if include:
            f.industries = _intersect(f.industries, values)
        else:
            f.exclude_industries = _union(f.exclude_industries, values)
        return None
    if dim is PreferenceDimension.WORK_MODE and (include or exclude):
        modes = [WorkMode(v) for v in _list_value(pref)]
        if include:
            f.work_modes = _intersect(f.work_modes, modes)
        else:
            f.exclude_work_modes = _union(f.exclude_work_modes, modes)
        return None
    if dim is PreferenceDimension.ROLE_TYPE and (include or exclude):
        roles = [RoleType(v) for v in _list_value(pref)]
        if include:
            f.role_types = _intersect(f.role_types, roles)
        else:
            f.exclude_role_types = _union(f.exclude_role_types, roles)
        return None
    if dim is PreferenceDimension.COMPANY_SIZE and (include or exclude):
        sizes = [CompanySize(v) for v in _list_value(pref)]
        if include:
            f.company_sizes = _intersect(f.company_sizes, sizes)
        else:
            f.exclude_company_sizes = _union(f.exclude_company_sizes, sizes)
        return None
    if dim is PreferenceDimension.SENIORITY and op is not PreferenceOperator.MATCHES:
        # in / not_in / gte / lte all become one list of allowed levels.
        f.seniorities = _intersect(f.seniorities, allowed_seniorities(pref))
        if not f.seniorities:
            return "these seniority rules allow no level at all"
        return None
    if dim is PreferenceDimension.LOCATION and isinstance(pref.value, LocationValue):
        loc = pref.value
        if include:
            # A job passes when it matches either list (LocationValue's rule).
            f.countries = _union(f.countries, loc.countries)
            f.cities = _union(f.cities, loc.cities)
            return None
        if exclude:
            f.exclude_countries = _union(f.exclude_countries, loc.countries)
            f.exclude_cities = _union(f.exclude_cities, loc.cities)
            return None
    if dim is PreferenceDimension.SALARY and isinstance(pref.value, SalaryValue):
        sal = pref.value
        if f.salary_currency not in (None, sal.currency):
            return "salary rules in two currencies cannot be one filter; the judge checks this one"
        f.salary_currency = sal.currency
        if op is PreferenceOperator.GTE:
            f.salary_min = max(f.salary_min or 0, sal.amount)
            return None
        if op is PreferenceOperator.LTE:
            f.salary_max = sal.amount if f.salary_max is None else min(f.salary_max, sal.amount)
            return None
    return f"{dim.value} with '{op.value}' is not a rule the filters can express"


# ------------------------------------------------------------- evaluation


def evaluate(pref: PreferenceData, job: JobData) -> Outcome:
    """Does ``job`` keep the rule ``pref``? ``unknown`` when the job does not say."""
    dim, op = pref.dimension, pref.operator
    if dim is PreferenceDimension.OTHER:
        return Outcome.UNKNOWN

    if dim is PreferenceDimension.LOCATION and isinstance(pref.value, LocationValue):
        hit = _location_hit(pref.value, job)
        if hit is None:
            return Outcome.UNKNOWN
        if op is PreferenceOperator.IN:
            return Outcome.PASSES if hit else Outcome.BREAKS
        return Outcome.BREAKS if hit else Outcome.PASSES

    if dim is PreferenceDimension.SALARY and isinstance(pref.value, SalaryValue):
        sal = pref.value
        if job.salary_currency != sal.currency:
            return Outcome.UNKNOWN  # no salary, or another currency: no exchange rates here
        if op is PreferenceOperator.GTE:
            top = job.salary_max if job.salary_max is not None else job.salary_min
            if top is None:
                return Outcome.UNKNOWN
            return Outcome.PASSES if top >= sal.amount else Outcome.BREAKS
        bottom = job.salary_min if job.salary_min is not None else job.salary_max
        if bottom is None:
            return Outcome.UNKNOWN
        return Outcome.PASSES if bottom <= sal.amount else Outcome.BREAKS

    if dim is PreferenceDimension.SENIORITY:
        if job.seniority is None:
            return Outcome.UNKNOWN
        return Outcome.PASSES if job.seniority in allowed_seniorities(pref) else Outcome.BREAKS

    job_value: str | None
    if dim is PreferenceDimension.INDUSTRY:
        job_value = job_industry(job)
    elif dim is PreferenceDimension.WORK_MODE:
        job_value = job.work_mode
    elif dim is PreferenceDimension.ROLE_TYPE:
        job_value = job.role_type
    elif dim is PreferenceDimension.COMPANY_SIZE:
        job_value = job_company_size(job)
    else:
        return Outcome.UNKNOWN
    if job_value is None:
        return Outcome.UNKNOWN
    inside = str(job_value) in _list_value(pref)
    if op is PreferenceOperator.IN:
        return Outcome.PASSES if inside else Outcome.BREAKS
    return Outcome.BREAKS if inside else Outcome.PASSES


def _location_hit(loc: LocationValue, job: JobData) -> bool | None:
    """True when the job is in one of the places, False when it is clearly not, None if unclear.

    A remote job whose countries are not stated is unclear: it may well be
    open to someone living in the place. A remote job that names countries
    is judged on those countries.
    """
    countries = {c.upper() for c in job.country_codes}
    if loc.countries and countries & set(loc.countries):
        return True
    places = [fold(p) for p in job.locations]
    if loc.cities and any(fold(city) in place for city in loc.cities for place in places):
        return True
    if not countries and not places:
        return None
    if job.work_mode is WorkMode.REMOTE:
        if not countries:
            return None
        if not loc.countries:
            # Only cities were named and the job is remote in some countries:
            # whether the person can take it from their city is for the judge.
            return None
    return False


def breaks_any(
    preferences: Sequence[PreferenceData], job: JobData
) -> tuple[int, PreferenceData] | None:
    """The first dealbreaker ``job`` breaks (index into ``preferences``), or None."""
    for index, pref in enumerate(preferences):
        if pref.kind is PreferenceKind.DEALBREAKER and evaluate(pref, job) is Outcome.BREAKS:
            return index, pref
    return None


# ------------------------------------------------------ words for people


def _money(amount: int | None, currency: str | None) -> str:
    return f"{currency or ''} {amount:,}".strip() if amount is not None else "unknown"


def job_fact(pref: PreferenceData, job: JobData) -> str:
    """What the job is, on the rule's dimension, in plain words ("fintech", "on site")."""
    dim = pref.dimension
    if dim is PreferenceDimension.INDUSTRY:
        value = job_industry(job)
        return _human(value) if value else "industry not stated"
    if dim is PreferenceDimension.WORK_MODE:
        return _human(job.work_mode) if job.work_mode else "work mode not stated"
    if dim is PreferenceDimension.ROLE_TYPE:
        return f"a {_human(job.role_type)} role" if job.role_type else "role type not stated"
    if dim is PreferenceDimension.COMPANY_SIZE:
        size = job_company_size(job)
        return f"{size} people" if size else "company size not stated"
    if dim is PreferenceDimension.SENIORITY:
        return f"{_human(job.seniority)} level" if job.seniority else "seniority not stated"
    if dim is PreferenceDimension.LOCATION:
        where = ", ".join(job.locations) or ", ".join(job.country_codes)
        mode = f" ({_human(job.work_mode)})" if job.work_mode else ""
        return f"in {where}{mode}" if where else "location not stated"
    if dim is PreferenceDimension.SALARY:
        if job.salary_min is None and job.salary_max is None:
            return "salary not stated"
        low = _money(job.salary_min, job.salary_currency)
        high = _money(job.salary_max, job.salary_currency)
        return f"pays {low} to {high}"
    return "not something the job data says"


def ruled_out_reason(pref: PreferenceData, job: JobData) -> str:
    """Short reason, in the person's terms: 'fintech; you said: "No fintech"'."""
    return f'{job_fact(pref, job)}; you said: "{pref.statement}"'


def unknown_checks(preferences: Sequence[PreferenceData], job: JobData) -> list[str]:
    """One to_check line per dealbreaker the job's data cannot settle."""
    checks = []
    for pref in preferences:
        if pref.kind is not PreferenceKind.DEALBREAKER:
            continue
        if pref.dimension is PreferenceDimension.OTHER:
            continue  # the judge reads the posting for these
        if evaluate(pref, job) is Outcome.UNKNOWN:
            checks.append(f'Check: {job_fact(pref, job)}; you said: "{pref.statement}"')
        elif (straddle := salary_straddle(pref, job)) is not None:
            checks.append(straddle)
    return checks


def soft_overlap(preferences: Sequence[PreferenceData], job: JobData) -> float:
    """Weighted share of soft preferences the job meets, in [0, 1]; 0.5 with none."""
    total = 0.0
    score = 0.0
    for pref in preferences:
        if (
            pref.kind is not PreferenceKind.PREFERENCE
            or pref.dimension is PreferenceDimension.OTHER
        ):
            continue
        outcome = evaluate(pref, job)
        total += pref.weight
        if outcome is Outcome.PASSES:
            score += pref.weight
        elif outcome is Outcome.UNKNOWN:
            score += pref.weight * 0.5
    return score / total if total else 0.5


__all__ = [
    "COMPANY_SIZE_RANK",
    "CompiledDealbreakers",
    "Outcome",
    "allowed_seniorities",
    "breaks_any",
    "compile_dealbreakers",
    "evaluate",
    "fold",
    "job_fact",
    "ruled_out_reason",
    "soft_overlap",
    "unknown_checks",
]


def salary_straddle(pref: PreferenceData, job: JobData) -> str | None:
    """A to_check line when a posted range reaches the person's minimum but starts below it.

    Such a job passes a salary dealbreaker (the top of the range is enough),
    so the person needs to know the offer could land under their line.
    """
    if pref.dimension is not PreferenceDimension.SALARY or not isinstance(pref.value, SalaryValue):
        return None
    if pref.operator is not PreferenceOperator.GTE or job.salary_min is None:
        return None
    if (job.salary_currency or "").upper() != pref.value.currency.upper():
        return None
    top = job.salary_max if job.salary_max is not None else job.salary_min
    if job.salary_min < pref.value.amount <= top:
        return (
            f"Check the offer: the posted range starts at "
            f"{_money(job.salary_min, job.salary_currency)}, below your "
            f"{_money(pref.value.amount, pref.value.currency)}"
        )
    return None


def checked_rules(preferences: Sequence[PreferenceData], job: JobData) -> list[str]:
    """Each dealbreaker the code can check, numbered as in the prompt, with its outcome."""
    lines = []
    for number, pref in enumerate(preferences, start=1):
        if (
            pref.kind is not PreferenceKind.DEALBREAKER
            or pref.dimension is PreferenceDimension.OTHER
        ):
            continue
        outcome = evaluate(pref, job)
        lines.append(
            f"Rule {number} ({pref.dimension.value}): {outcome.value}; the job: {job_fact(pref, job)}"
        )
    return lines


# --- functions a person said they do not want (P2-S8) ------------------------------

_FUNCTION_WORDS: dict[str, tuple[str, ...]] = {
    "operations": ("operations", "ops", "program management", "project management"),
    "sales": ("sales", "selling"),
    "marketing": ("marketing",),
    "product": ("product management", "product manager"),
    "customer_success": ("customer success", "support"),
    "finance": ("finance", "accounting"),
    "people": ("hr", "recruiting", "people ops"),
    "legal": ("legal",),
    "design": ("design",),
    "data": ("analytics",),
    "research": ("research",),
}
# A ban ends with its clause: "not operations, but I like sales" bans operations only
# (P2-S10: the check fires only on what the person actually ruled out).
_CLAUSE_END = re.compile(r"[,.;:!?()]|\b(?:but|though|although|while|and i|i would|i'd)\b")
_NOT_A_BAN = frozenset({"only", "just", "necessarily", "sure", "against", "opposed"})
_NEGATION = re.compile(
    r"\b(not|never|no|don't|do not|won't|will not|rather not|no more|away from|out of)\b"
)


def excluded_functions(preferences: Sequence[PreferenceData]) -> dict[str, PreferenceData]:
    """Job functions (``role_type`` values) the person said they do not want.

    From a ``role_type not_in`` rule of any kind, and from the wording of a
    role_type or ``other`` rule ("keep leading engineering teams, not move into
    operations"). Dealbreakers are already enforced by the hard filter; this
    covers what the person said in a preference.
    """
    out: dict[str, PreferenceData] = {}
    for pref in preferences:
        if (
            pref.dimension is PreferenceDimension.ROLE_TYPE
            and pref.operator is PreferenceOperator.NOT_IN
        ):
            for value in _list_value(pref):
                out.setdefault(value, pref)
        if pref.dimension not in (PreferenceDimension.ROLE_TYPE, PreferenceDimension.OTHER):
            continue
        text = fold(pref.statement)
        for match in _NEGATION.finditer(text):
            clause = _CLAUSE_END.split(text[match.end() :], maxsplit=1)[0]
            said = re.findall(r"[a-z0-9']+", clause)[:6]
            if said and said[0] in _NOT_A_BAN:
                continue  # "not only sales" widens what they want; it bans nothing
            tail = " " + " ".join(said) + " "
            for role, words in _FUNCTION_WORDS.items():
                if any(f" {w} " in tail for w in words):
                    out.setdefault(role, pref)
    return out
