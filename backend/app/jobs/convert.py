"""Rows to contracts, and the hashes ingestion keys on."""

from __future__ import annotations

import json
import re

from app.contracts import CompanyData, JobData, JobRecord, content_hash
from app.jobs.connectors import Pay, RawPosting
from app.jobs.models import Company, Job, JobSource


def posting_hash(posting: RawPosting) -> str:
    """Changes when anything enrichment reads changes (not the URL or the dates)."""
    return content_hash(
        posting.title,
        posting.description,
        "|".join(posting.locations),
        json.dumps(posting.facts(), sort_keys=True),
    )


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def dedupe_key(company_id: object, posting: RawPosting) -> str:
    """Same company, title, places and text: the same posting, whatever the board."""
    places = "|".join(sorted(_norm(loc) for loc in posting.locations))
    return content_hash(str(company_id), _norm(posting.title), places, _norm(posting.description))


def posting_from_row(job: Job, source: JobSource) -> RawPosting:
    """Rebuild the raw posting from what was stored, so enrichment can rerun later."""
    facts = job.source_facts or {}
    pay = facts.get("pay")
    return RawPosting(
        source=source.kind,  # type: ignore[arg-type]
        board_token=source.board_token or "",
        external_id=job.external_id or "",
        title=job.title,
        description=job.description,
        url=job.url,
        locations=list(facts.get("locations") or job.locations),
        department=facts.get("department"),
        workplace=facts.get("workplace"),
        employment=facts.get("employment"),
        pay=Pay(pay["min"], pay["max"], pay["currency"], pay.get("interval", "year"))
        if pay
        else None,
        posted_at=job.posted_at,
    )


def company_data(company: Company) -> CompanyData:
    return CompanyData.model_validate(company)


def job_data(job: Job, company: Company, source: JobSource | None) -> JobData:
    return JobData(
        company=company_data(company),
        source=source.kind if source is not None else "hosted",
        board_token=source.board_token if source is not None else None,
        external_id=job.external_id,
        url=job.url,
        title=job.title,
        description=job.description,
        locations=list(job.locations or []),
        country_codes=list(job.country_codes or []),
        work_mode=job.work_mode,
        seniority=job.seniority,
        employment_type=job.employment_type,
        role_type=job.role_type,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        industry=job.industry,
        skills=list(job.skills or []),
        summary=job.summary,
        origin=job.origin,
        posted_at=job.posted_at,
    )


def job_record(job: Job, company: Company, source: JobSource | None) -> JobRecord:
    data = job_data(job, company, source)
    return JobRecord(
        **data.model_dump(),
        id=job.id,
        company_id=job.company_id,
        content_hash=job.content_hash,
        first_seen=job.first_seen,
        last_seen=job.last_seen,
        closed_at=job.closed_at,
    )


STRUCTURED_FIELDS = (
    "locations", "country_codes", "work_mode", "seniority", "employment_type", "role_type",
    "salary_min", "salary_max", "salary_currency", "industry", "skills", "summary",
)  # fmt: skip


def apply_enrichment(job: Job, data: JobData) -> None:
    job.locations = data.locations
    job.country_codes = list(data.country_codes)
    job.work_mode = data.work_mode
    job.seniority = data.seniority
    job.employment_type = data.employment_type
    job.role_type = data.role_type
    job.salary_min = data.salary_min
    job.salary_max = data.salary_max
    job.salary_currency = data.salary_currency
    job.industry = data.industry
    job.skills = data.skills
    job.summary = data.summary


def copy_structured(target: Job, canonical: Job) -> None:
    for name in STRUCTURED_FIELDS:
        value = getattr(canonical, name)
        setattr(target, name, list(value) if isinstance(value, list) else value)
    target.enriched_hash = target.content_hash
    target.enrichment_version = canonical.enrichment_version
    target.embedding = canonical.embedding
    target.embedding_model = canonical.embedding_model
    target.embedding_version = canonical.embedding_version
    target.embedding_dim = canonical.embedding_dim
    target.embedding_hash = canonical.embedding_hash
