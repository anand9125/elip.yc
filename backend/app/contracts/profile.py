"""A person's profile: what a resume parses into and what matching reads."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import Field

from app.contracts.base import Contract, CountryCode
from app.contracts.enums import ProfileVisibility, Seniority


class ExperienceData(Contract):
    company: str
    title: str
    location: str | None = None
    # Month precision: the day is always 1. ``end_date`` is None for a current job.
    start_date: date | None = None
    end_date: date | None = None
    is_current: bool = False
    bullets: list[str] = Field(default_factory=list)


class EducationData(Contract):
    institution: str
    degree: str | None = None  # "B.Tech", "MSc"
    field: str | None = None  # "Computer Science"
    start_year: int | None = Field(default=None, ge=1950, le=2100)
    end_year: int | None = Field(default=None, ge=1950, le=2100)


class SkillData(Contract):
    name: str  # as written, e.g. "PostgreSQL"
    years: float | None = Field(default=None, ge=0, le=60)


class ContactData(Contract):
    """Contact details. Never shown to a company before an accepted introduction."""

    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    links: list[str] = Field(default_factory=list)  # LinkedIn, GitHub, portfolio


class ProfileData(Contract):
    """The structured profile. Resume parsing (P1-S3) produces exactly this."""

    contact: ContactData = Field(default_factory=ContactData)
    headline: str | None = None  # one line, e.g. "Backend engineer, payments"
    summary: str | None = None
    years_experience: float | None = Field(default=None, ge=0, le=60)
    seniority: Seniority | None = None
    current_title: str | None = None
    current_company: str | None = None
    location: str | None = None  # free text, e.g. "Bengaluru, India"
    country: CountryCode | None = None
    work_authorization: str | None = None  # notes, e.g. "Indian citizen; needs US visa"
    experiences: list[ExperienceData] = Field(default_factory=list)  # newest first
    education: list[EducationData] = Field(default_factory=list)
    skills: list[SkillData] = Field(default_factory=list)


class ProfileRecord(ProfileData):
    """A stored profile, as its owner sees it."""

    id: uuid.UUID
    user_id: uuid.UUID
    visibility: ProfileVisibility
    content_hash: str | None = None  # changes when anything matching reads changes
    created_at: datetime
    updated_at: datetime


class CompanyProfileView(Contract):
    """A profile as a company may see it: no contact details, ever.

    Built only by ``people.service.get_profile_for_company``, which applies
    visibility and employer blocks first.
    """

    id: uuid.UUID
    headline: str | None = None
    summary: str | None = None
    years_experience: float | None = None
    seniority: Seniority | None = None
    current_title: str | None = None
    current_company: str | None = None
    location: str | None = None
    country: CountryCode | None = None
    work_authorization: str | None = None
    experiences: list[ExperienceData] = Field(default_factory=list)
    education: list[EducationData] = Field(default_factory=list)
    skills: list[SkillData] = Field(default_factory=list)


class ProfileSearchFilters(Contract):
    """Filters for the company-side search over profiles."""

    countries: list[CountryCode] = Field(default_factory=list)
    seniorities: list[Seniority] = Field(default_factory=list)
    min_years_experience: float | None = Field(default=None, ge=0)
    exclude_profile_ids: list[uuid.UUID] = Field(default_factory=list)


class ProfileSearchHit(Contract):
    profile: CompanyProfileView
    score: float  # fused score, higher is better
    vector_score: float | None = None  # cosine similarity, -1..1
