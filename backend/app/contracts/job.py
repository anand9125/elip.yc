"""Jobs: the cleaned posting, search filters and search hits."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from app.contracts.base import Contract, CountryCode, CurrencyCode
from app.contracts.enums import (
    CompanySize,
    EmploymentType,
    Industry,
    JobOrigin,
    JobSourceKind,
    RoleType,
    Seniority,
    WorkMode,
)


class CompanyData(Contract):
    name: str
    domain: str | None = None  # "stripe.com"; lower case, no scheme
    logo_url: str | None = None
    industry: Industry | None = None
    size: CompanySize | None = None
    is_customer: bool = False


class JobData(Contract):
    """A cleaned job posting. Ingestion (P1-S2) produces exactly this, and the
    fixtures in ``backend/fixtures/jobs`` are stored in this shape."""

    company: CompanyData
    source: JobSourceKind
    board_token: str | None = None  # the company's board on the source; None for hosted
    external_id: str | None = None  # the posting's id on the source; None for hosted
    url: str | None = None
    title: str
    description: str  # plain text, no HTML
    locations: list[str] = Field(default_factory=list)  # as posted: "Bengaluru, India"
    country_codes: list[CountryCode] = Field(default_factory=list)
    work_mode: WorkMode | None = None
    seniority: Seniority | None = None
    employment_type: EmploymentType | None = None
    role_type: RoleType | None = None
    # Yearly base salary in whole units of ``salary_currency``.
    salary_min: int | None = Field(default=None, ge=0)
    salary_max: int | None = Field(default=None, ge=0)
    salary_currency: CurrencyCode | None = None
    industry: Industry | None = None
    skills: list[str] = Field(default_factory=list)
    summary: str | None = None  # two or three sentences
    origin: JobOrigin = JobOrigin.PUBLIC
    posted_at: datetime | None = None


class JobRecord(JobData):
    """A stored job."""

    id: uuid.UUID
    company_id: uuid.UUID
    content_hash: str
    first_seen: datetime
    last_seen: datetime
    closed_at: datetime | None = None  # set when the posting is gone; never recommended after

    @property
    def is_open(self) -> bool:
        return self.closed_at is None


class JobSearchFilters(Contract):
    """Hard filters for job search. Lists are "any of"; an empty list means no filter.

    A job whose value for a filtered field is unknown (NULL or empty) passes an
    include filter when ``include_unknown`` is true, and always passes an
    exclude filter. The judge then has to check it.
    """

    open_only: bool = True
    origin: JobOrigin | None = None

    countries: list[CountryCode] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)  # case-insensitive match in locations
    work_modes: list[WorkMode] = Field(default_factory=list)
    seniorities: list[Seniority] = Field(default_factory=list)
    employment_types: list[EmploymentType] = Field(default_factory=list)
    role_types: list[RoleType] = Field(default_factory=list)
    industries: list[Industry] = Field(default_factory=list)
    company_sizes: list[CompanySize] = Field(default_factory=list)

    exclude_countries: list[CountryCode] = Field(default_factory=list)
    exclude_cities: list[str] = Field(default_factory=list)
    exclude_work_modes: list[WorkMode] = Field(default_factory=list)
    exclude_seniorities: list[Seniority] = Field(default_factory=list)
    exclude_role_types: list[RoleType] = Field(default_factory=list)
    exclude_industries: list[Industry] = Field(default_factory=list)
    exclude_company_sizes: list[CompanySize] = Field(default_factory=list)
    exclude_company_domains: list[str] = Field(default_factory=list)  # employer blocks
    exclude_company_ids: list[uuid.UUID] = Field(default_factory=list)
    exclude_job_ids: list[uuid.UUID] = Field(default_factory=list)

    # A job passes when its top of range is at least ``salary_min`` in the same currency.
    salary_min: int | None = Field(default=None, ge=0)
    # A job passes when its bottom of range is at most ``salary_max`` in the same currency.
    salary_max: int | None = Field(default=None, ge=0)
    salary_currency: CurrencyCode | None = None

    first_seen_after: datetime | None = None
    include_unknown: bool = True


class JobSearchHit(Contract):
    job: JobRecord
    score: float  # fused score (reciprocal rank fusion), higher is better
    vector_score: float | None = None  # cosine similarity, -1..1; None if no vector leg
    text_score: float | None = None  # full-text rank; None if no text leg
