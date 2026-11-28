"""Public pages for hosted jobs (P3-S4): no sign-in, shareable, safe to cache.

A hosted job (a role a customer published) gets one short random token the
first time its page is asked for. The public slug is ``<title words>-<token>``;
only the token is looked up, so the link keeps working when the title changes.

What a page shows comes from the job row and the organization's public
profile only: never anything about a member or a candidate.
"""

from __future__ import annotations

import re
import secrets
import time
import unicodedata
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import ForeignKey, String, Uuid, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import JobOrigin
from app.core.auth_config import get_auth_settings
from app.core.db import Base
from app.core.errors import AppError, NotFoundError, RateLimitedError
from app.jobs.models import Company, Job

TOKEN_CHARS = "abcdefghijkmnpqrstuvwxyz23456789"  # no 0/o, 1/l
TOKEN_LENGTH = 10  # 32**10 ≈ 1.1e15
TITLE_WORDS_MAX = 60


class JobPublicPage(Base):
    """The public token of one hosted job."""

    __tablename__ = "job_public_pages"

    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    token: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)


class JobGoneError(AppError):
    status_code = 410
    code = "job_closed"


# --- slugs --------------------------------------------------------------------------


def _title_words(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return words[:TITLE_WORDS_MAX].rstrip("-") or "job"


def slug_of(title: str, token: str) -> str:
    return f"{_title_words(title)}-{token}"


def token_of(slug: str) -> str | None:
    token = slug.rsplit("-", 1)[-1].lower()
    if len(token) != TOKEN_LENGTH or any(c not in TOKEN_CHARS for c in token):
        return None
    return token


def _new_token() -> str:
    return "".join(secrets.choice(TOKEN_CHARS) for _ in range(TOKEN_LENGTH))


def page_path(slug: str) -> str:
    return f"/jobs/{slug}"


def page_url(slug: str) -> str:
    return get_auth_settings().web_origin.rstrip("/") + page_path(slug)


async def public_slug(session: AsyncSession, job_id: uuid.UUID) -> str:
    """The public slug of a hosted job, made on first use. ``NotFoundError`` when
    the job is not hosted. Never commits."""
    job = await session.get(Job, job_id)
    if job is None or job.origin != JobOrigin.HOSTED.value:
        raise NotFoundError("Only a hosted job has a public page.")
    token = await session.scalar(select(JobPublicPage.token).where(JobPublicPage.job_id == job_id))
    while token is None:
        candidate = _new_token()
        try:
            async with session.begin_nested():
                session.add(JobPublicPage(job_id=job_id, token=candidate))
            token = candidate
        except IntegrityError:  # token collision or a concurrent first use
            token = await session.scalar(
                select(JobPublicPage.token).where(JobPublicPage.job_id == job_id)
            )
    return slug_of(job.title, token)


async def public_slugs(session: AsyncSession, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Existing slugs only (no new tokens), for lists."""
    if not job_ids:
        return {}
    rows = await session.execute(
        select(JobPublicPage.job_id, JobPublicPage.token, Job.title)
        .join(Job, Job.id == JobPublicPage.job_id)
        .where(JobPublicPage.job_id.in_(job_ids))
    )
    return {job_id: slug_of(title, token) for job_id, token, title in rows}


# --- the page -----------------------------------------------------------------------


class PublicCompany(BaseModel):
    name: str
    description: str | None = None
    website: str | None = None


class PublicSalary(BaseModel):
    min: int | None = None
    max: int | None = None
    currency: str
    period: str = "year"


class PublicJob(BaseModel):
    slug: str
    url: str
    job_id: uuid.UUID
    title: str
    company: PublicCompany
    summary: str | None = None
    description: str
    locations: list[str]
    country_codes: list[str]
    work_mode: str | None = None
    seniority: str | None = None
    employment_type: str | None = None
    role_type: str | None = None
    industry: str | None = None
    skills: list[str]
    salary: PublicSalary | None = None
    posted_at: datetime
    apply_requires_sign_in: bool = True
    json_ld: dict[str, Any]


@dataclass(frozen=True)
class RoleInfo:
    """What the companies module tells this page about the role behind a job."""

    status: str  # RoleStatus value
    organization_name: str
    organization_description: str | None
    organization_domain: str | None


_EMPLOYMENT = {
    "full_time": "FULL_TIME",
    "part_time": "PART_TIME",
    "contract": "CONTRACTOR",
    "internship": "INTERN",
    "temporary": "TEMPORARY",
}


def job_posting_ld(page: PublicJob) -> dict[str, Any]:
    """A schema.org JobPosting built from real fields only: a field we do not
    know is left out, never guessed."""
    org: dict[str, Any] = {"@type": "Organization", "name": page.company.name}
    if page.company.website:
        org["sameAs"] = page.company.website
    ld: dict[str, Any] = {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": page.title,
        "description": page.description,
        "datePosted": page.posted_at.date().isoformat(),
        "hiringOrganization": org,
        "identifier": {"@type": "PropertyValue", "name": page.company.name, "value": page.slug},
        "url": page.url,
        "directApply": True,
    }
    if page.employment_type in _EMPLOYMENT:
        ld["employmentType"] = _EMPLOYMENT[page.employment_type]
    if page.work_mode == "remote":
        ld["jobLocationType"] = "TELECOMMUTE"
        if page.country_codes:
            ld["applicantLocationRequirements"] = [
                {"@type": "Country", "name": cc} for cc in page.country_codes
            ]
    country = {"addressCountry": page.country_codes[0]} if len(page.country_codes) == 1 else {}
    places: list[dict[str, Any]] = [
        {
            "@type": "Place",
            "address": {"@type": "PostalAddress", "addressLocality": loc, **country},
        }
        for loc in page.locations
    ]
    if not places and page.work_mode != "remote" and page.country_codes:
        places = [
            {"@type": "Place", "address": {"@type": "PostalAddress", "addressCountry": cc}}
            for cc in page.country_codes
        ]
    if places:
        ld["jobLocation"] = places
    if page.salary is not None:
        value: dict[str, Any] = {"@type": "QuantitativeValue", "unitText": "YEAR"}
        if page.salary.min is not None:
            value["minValue"] = page.salary.min
        if page.salary.max is not None:
            value["maxValue"] = page.salary.max
        ld["baseSalary"] = {
            "@type": "MonetaryAmount",
            "currency": page.salary.currency,
            "value": value,
        }
    if page.skills:
        ld["skills"] = ", ".join(page.skills)
    if page.industry:
        ld["industry"] = page.industry
    return ld


async def get_public_job(session: AsyncSession, slug: str) -> PublicJob:
    """The public page of an open hosted job.

    ``NotFoundError`` for an unknown slug or a job that is not hosted;
    ``JobGoneError`` (410) when its role is paused or closed.
    """
    from app.companies import service as companies_service  # late: companies imports jobs

    token = token_of(slug)
    if token is None:
        raise NotFoundError("No such job.")
    job = await session.scalar(
        select(Job)
        .join(JobPublicPage, JobPublicPage.job_id == Job.id)
        .where(JobPublicPage.token == token)
    )
    if job is None or job.origin != JobOrigin.HOSTED.value:
        raise NotFoundError("No such job.")
    info = await companies_service.role_info_for_job(session, job.id)
    if info is None:
        raise NotFoundError("No such job.")
    if info.status != "open" or job.closed_at is not None:
        raise JobGoneError("This job is no longer taking applications.")
    company = await session.get(Company, job.company_id)
    domain = info.organization_domain or (company.domain if company else None)
    salary = None
    if job.salary_currency and (job.salary_min is not None or job.salary_max is not None):
        salary = PublicSalary(min=job.salary_min, max=job.salary_max, currency=job.salary_currency)
    current = slug_of(job.title, token)
    page = PublicJob(
        slug=current,
        url=page_url(current),
        job_id=job.id,
        title=job.title,
        company=PublicCompany(
            name=info.organization_name,
            description=info.organization_description,
            website=f"https://{domain}" if domain else None,
        ),
        summary=job.summary,
        description=job.description,
        locations=list(job.locations or []),
        country_codes=list(job.country_codes or []),
        work_mode=job.work_mode,
        seniority=job.seniority,
        employment_type=job.employment_type,
        role_type=job.role_type,
        industry=job.industry,
        skills=list(job.skills or []),
        salary=salary,
        posted_at=job.posted_at or job.first_seen,
        json_ld={},
    )
    page.json_ld = job_posting_ld(page)
    return page


# --- rate limit ---------------------------------------------------------------------


class RateLimiter:
    """A sliding window per client address, in this process's memory."""

    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str) -> None:
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            raise RateLimitedError("Too many requests. Try again in a minute.")
        hits.append(now)
        if len(self._hits) > 10_000:  # forget idle clients
            for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - self.window]:
                del self._hits[k]

    def reset(self) -> None:
        self._hits.clear()


limiter = RateLimiter(limit=120, window_seconds=60)
