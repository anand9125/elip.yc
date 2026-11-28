"""Stub targets: the same shape as the real targets, with no LLM.

They let every suite run end to end before P1-S2, P1-S3 and P1-S6 merge.
They are deliberately simple, so their numbers are a floor, not a goal:

- ``enrich_posting`` returns the posting unchanged (everything unknown).
- ``parse_resume_text`` finds the email and takes the first line as the name.
- ``judge_pair`` applies the dealbreakers to the job's structured fields by
  rule and keeps everything else as a ``stretch``.
"""

from __future__ import annotations

import re

from app.contracts import (
    SENIORITY_RANK,
    CompanyData,
    ContactData,
    JobData,
    JudgeVerdict,
    LocationValue,
    MatchLabel,
    MatchStatus,
    PreferenceData,
    PreferenceDimension,
    PreferenceKind,
    PreferenceOperator,
    ProfileData,
    SalaryValue,
    Seniority,
)
from app.jobs.connectors.base import RawPosting

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


async def enrich_posting(posting: RawPosting, company: CompanyData) -> JobData:
    return JobData(
        company=company,
        source=posting.source,
        board_token=posting.board_token,
        external_id=posting.external_id,
        url=posting.url,
        title=posting.title,
        description=posting.description,
        locations=list(posting.locations),
    )


async def parse_resume_text(text: str) -> ProfileData:
    email = _EMAIL.search(text)
    first = next((line.strip() for line in text.splitlines() if line.strip()), None)
    name = first.title() if first and len(first) <= 60 and "@" not in first else None
    return ProfileData(contact=ContactData(full_name=name, email=email[0] if email else None))


def _job_value(job: JobData, dimension: PreferenceDimension) -> list[str]:
    """The job's values for a dimension, as strings. Empty means unknown."""
    values: list[object]
    match dimension:
        case PreferenceDimension.INDUSTRY:
            values = [job.industry or job.company.industry]
        case PreferenceDimension.WORK_MODE:
            values = [job.work_mode]
        case PreferenceDimension.ROLE_TYPE:
            values = [job.role_type]
        case PreferenceDimension.COMPANY_SIZE:
            values = [job.company.size]
        case PreferenceDimension.SENIORITY:
            values = [job.seniority]
        case _:
            values = []
    return [str(v) for v in values if v is not None]


def breaks(pref: PreferenceData, job: JobData) -> bool:
    """True when the job states a value that breaks this rule. Unknown never breaks."""
    dim, op, value = pref.dimension, pref.operator, pref.value
    if dim is PreferenceDimension.OTHER:
        return False
    if dim is PreferenceDimension.LOCATION:
        assert isinstance(value, LocationValue)
        if not job.country_codes and not job.locations:
            return False
        cities = [c.lower() for c in value.cities]
        hit = bool(set(value.countries) & set(job.country_codes)) or any(
            city in loc.lower() for loc in job.locations for city in cities
        )
        return not hit if op is PreferenceOperator.IN else hit
    if dim is PreferenceDimension.SALARY:
        assert isinstance(value, SalaryValue)
        if job.salary_currency != value.currency:
            return False
        if op is PreferenceOperator.GTE:
            top = job.salary_max or job.salary_min
            return top is not None and top < value.amount
        bottom = job.salary_min or job.salary_max
        return bottom is not None and bottom > value.amount
    stated = _job_value(job, dim)
    if not stated:
        return False
    if dim is PreferenceDimension.SENIORITY and op in (
        PreferenceOperator.GTE,
        PreferenceOperator.LTE,
    ):
        assert isinstance(value, str)
        have, line = SENIORITY_RANK[Seniority(stated[0])], SENIORITY_RANK[Seniority(value)]
        return have < line if op is PreferenceOperator.GTE else have > line
    assert isinstance(value, list)
    inside = bool(set(stated) & set(value))
    return not inside if op is PreferenceOperator.IN else inside


async def judge_pair(
    profile: ProfileData, preferences: list[PreferenceData], job: JobData
) -> JudgeVerdict:
    for pref in preferences:
        if pref.kind is PreferenceKind.DEALBREAKER and breaks(pref, job):
            return JudgeVerdict(
                status=MatchStatus.RULED_OUT,
                headline_reason=f"Breaks a dealbreaker: {pref.statement}",
                ruled_out_reason=pref.statement,
            )
    return JudgeVerdict(
        status=MatchStatus.KEPT,
        label=MatchLabel.STRETCH,
        headline_reason=f"{job.title} at {job.company.name}",
        reasons=[f"Current role: {profile.current_title}"] if profile.current_title else [],
        to_check=["Not judged: rule-based stub"],
    )
