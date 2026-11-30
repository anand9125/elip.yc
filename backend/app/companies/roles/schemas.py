"""Shapes for roles and shortlists: the intake output, the editable fields and the views."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.companies.explain.schemas import CompanyExplanation  # P3-S6
from app.companies.models import ShortlistStatus, ShortlistVerdict
from app.contracts import (
    CompanyProfileView,
    CountryCode,
    CurrencyCode,
    EmploymentType,
    Industry,
    MatchLabel,
    RoleStatus,
    RoleType,
    Seniority,
    WorkMode,
)


class RoleIntake(BaseModel):
    """What the ``fast``-tier intake call returns (prompt ``role_intake``)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None
    seniority: Seniority | None
    work_mode: WorkMode | None
    employment_type: EmploymentType | None
    locations: list[str]
    country_codes: list[str]
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    salary_quote: str | None
    role_type: RoleType | None
    industry: Industry | None
    skills: list[str]
    summary: str | None


class RoleFields(BaseModel):
    """The structured role. Every field is editable by a member before publishing.
    Unknown stays ``None`` or empty."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    seniority: Seniority | None = None
    work_mode: WorkMode | None = None
    employment_type: EmploymentType | None = None
    locations: list[str] = Field(default_factory=list)
    country_codes: list[CountryCode] = Field(default_factory=list)
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    salary_currency: CurrencyCode | None = None
    role_type: RoleType | None = None
    industry: Industry | None = None
    skills: list[str] = Field(default_factory=list)
    summary: str | None = None


class CreateRole(BaseModel):
    """``fields``: the structured role when the member already answered each
    question (the guided setup). Then nothing is read out of the description."""

    description: str = Field(min_length=20, max_length=30000)
    fields: RoleFields | None = None


class UpdateRole(BaseModel):
    """Only the fields sent are changed. ``description`` replaces the raw text."""

    model_config = ConfigDict(extra="forbid")

    description: str | None = Field(default=None, min_length=20, max_length=30000)
    fields: RoleFields | None = None


class RoleView(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    status: RoleStatus
    description: str
    fields: RoleFields
    job_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ShortlistEntry(BaseModel):
    """One person on a shortlist, as the company sees them. No contact details."""

    profile: CompanyProfileView
    match_id: uuid.UUID
    label: MatchLabel | None
    headline_reason: str
    reasons: list[str]
    gaps: list[str]
    to_check: list[str]
    appeal: str | None
    feedback: ShortlistVerdict | None = None
    feedback_reason: str | None = None
    explanation: CompanyExplanation | None = None  # P3-S6: the full company explanation


class ShortlistView(BaseModel):
    role_id: uuid.UUID
    shortlist_id: uuid.UUID | None
    status: ShortlistStatus | Literal["none"]
    created_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    entries: list[ShortlistEntry] = Field(default_factory=list)


class FeedbackIn(BaseModel):
    verdict: ShortlistVerdict
    reason: str | None = Field(default=None, max_length=2000)


class FeedbackView(BaseModel):
    role_id: uuid.UUID
    profile_id: uuid.UUID
    verdict: ShortlistVerdict
    reason: str | None
