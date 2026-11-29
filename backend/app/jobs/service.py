"""The public interface of the `jobs` module.

Other modules call these functions and nothing else in this package. The
store behind them (pgvector today) is hidden here on purpose.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import (
    CompanyData,
    JobData,
    JobOrigin,
    JobRecord,
    JobSearchFilters,
    JobSearchHit,
    content_hash,
)
from app.core.errors import NotFoundError
from app.jobs.convert import apply_enrichment
from app.jobs.embedding import embed_jobs
from app.jobs.models import Company, Job, JobSource
from app.jobs.search import (
    LEG_DEPTH,
    MAX_LIMIT,
    filter_clauses,
    fuse,
    load_records,
    text_leg,
    vector_leg,
)

logger = logging.getLogger(__name__)


async def search(
    session: AsyncSession,
    *,
    query: str | None = None,
    embedding: list[float] | None = None,
    filters: JobSearchFilters | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[JobSearchHit]:
    """Hybrid search over jobs, best first.

    Two legs, merged by reciprocal rank fusion: vector similarity against
    ``embedding`` (a 768-dimension query vector) and full-text search for
    ``query``. When only ``query`` is given it is also embedded here
    (``kind="query"``, interactive lane). With neither, jobs are filtered
    only and ordered newest first.

    ``filters`` are applied before ranking. The default filters return open
    jobs only. ``limit`` is capped at 500.
    """
    filters = filters or JobSearchFilters()
    limit = max(0, min(limit, MAX_LIMIT))
    offset = max(0, offset)
    where = filter_clauses(filters)
    query = (query or "").strip() or None

    if query is None and embedding is None:
        ids = (
            await session.scalars(
                select(Job.id)
                .where(*where)
                .order_by(Job.first_seen.desc(), Job.id)
                .offset(offset)
                .limit(limit)
            )
        ).all()
        records = await load_records(session, ids)
        return [JobSearchHit(job=records[i], score=0.0) for i in ids if i in records]

    if embedding is None and query is not None:
        try:
            embedding = (
                await llm.embed([query], kind="query", lane="interactive", purpose="jobs.search")
            )[0]
        except llm.EmbeddingError as exc:  # search still answers, on text alone
            logger.warning(
                "query embedding failed; text search only", extra={"error": str(exc)[:200]}
            )

    depth = max(LEG_DEPTH, offset + limit)
    legs: dict[str, list[tuple[uuid.UUID, float]]] = {}
    if embedding is not None:
        spec = llm.embedding_spec()
        rows = (
            await session.execute(vector_leg(embedding, spec.model, spec.version, where, depth))
        ).all()
        legs["vector"] = [(r.id, float(r.score)) for r in rows]
    if query is not None:
        legs["text"] = await text_leg(session, query, where, depth)

    fused = fuse(legs)[offset : offset + limit]
    records = await load_records(session, [i for i, _, _ in fused])
    return [
        JobSearchHit(
            job=records[i],
            score=score,
            vector_score=raw.get("vector"),
            text_score=raw.get("text"),
        )
        for i, score, raw in fused
        if i in records
    ]


async def count(session: AsyncSession, filters: JobSearchFilters | None = None) -> int:
    """How many jobs pass ``filters``. The funnel uses it for its stage counts."""
    where = filter_clauses(filters or JobSearchFilters())
    return int(await session.scalar(select(func.count()).select_from(Job).where(*where)) or 0)


async def get(session: AsyncSession, job_id: uuid.UUID) -> JobRecord:
    """One job, open or closed. Raises ``NotFoundError`` when there is none."""
    records = await load_records(session, [job_id])
    if job_id not in records:
        raise NotFoundError(f"No job {job_id}.")
    return records[job_id]


async def get_many(session: AsyncSession, job_ids: Sequence[uuid.UUID]) -> list[JobRecord]:
    """Jobs by id, in the order asked for. Ids with no job are left out."""
    records = await load_records(session, job_ids)
    return [records[i] for i in job_ids if i in records]


# --- hosted jobs (added by P3-S2; decision B4) ----------------------------------------
# A customer's role is a ``hosted`` job: no board, no source row, written here and
# embedded like any job, so the same engine matches it.


async def ensure_company(session: AsyncSession, company: CompanyData) -> uuid.UUID:
    """The ``companies`` row for this domain (or, without a domain, a new one),
    marked as a customer. Returns its id."""
    domain = (company.domain or "").strip().lower() or None
    row = await session.scalar(select(Company).where(Company.domain == domain)) if domain else None
    if row is None:
        row = Company(name=company.name, domain=domain, industry=company.industry)
        session.add(row)
    row.is_customer = True
    await session.flush()
    return row.id


def _hosted_hash(data: JobData) -> str:
    fields = data.model_dump(
        mode="json", exclude={"company", "source", "board_token", "external_id", "posted_at"}
    )
    return content_hash(json.dumps(fields, sort_keys=True))


def _write_hosted(job: Job, data: JobData) -> None:
    job.title = data.title[:500]
    job.description = data.description
    job.url = None
    apply_enrichment(job, data)
    job.content_hash = _hosted_hash(data)
    job.enriched_hash = job.content_hash
    job.enrichment_version = "hosted"


async def create_hosted_job(
    session: AsyncSession, company_id: uuid.UUID, data: JobData
) -> JobRecord:
    """Store an open ``hosted`` job for the company from ``data`` and embed it."""
    now = datetime.now(UTC)
    job = Job(
        company_id=company_id,
        origin=JobOrigin.HOSTED.value,
        first_seen=now,
        last_seen=now,
        posted_at=now,
    )
    _write_hosted(job, data)
    session.add(job)
    await session.flush()
    await embed_jobs(session, [job])
    return await get(session, job.id)


async def update_hosted_job(session: AsyncSession, job_id: uuid.UUID, data: JobData) -> JobRecord:
    """Rewrite a hosted job from ``data`` (new content hash; re-embedded when the
    text changed). Reopens it when it was closed. Raises ``NotFoundError`` when
    there is no such hosted job."""
    job = await session.get(Job, job_id)
    if job is None or job.origin != JobOrigin.HOSTED.value:
        raise NotFoundError(f"No hosted job {job_id}.")
    _write_hosted(job, data)
    job.closed_at = None
    job.last_seen = datetime.now(UTC)
    await session.flush()
    await embed_jobs(session, [job])
    return await get(session, job.id)


async def close_hosted_job(session: AsyncSession, job_id: uuid.UUID) -> None:
    """Close a hosted job: it is never recommended again. Closing twice is a no-op."""
    job = await session.get(Job, job_id)
    if job is None or job.origin != JobOrigin.HOSTED.value:
        raise NotFoundError(f"No hosted job {job_id}.")
    if job.closed_at is None:
        job.closed_at = datetime.now(UTC)
        await session.flush()


# --- public pages (P3-S4) ------------------------------------------------------------


async def public_slug(session: AsyncSession, job_id: uuid.UUID) -> str:
    """The public page slug of a hosted job (made on first use)."""
    from app.jobs import public

    return await public.public_slug(session, job_id)


async def public_slugs(session: AsyncSession, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Existing public slugs of these jobs (none are made)."""
    from app.jobs import public

    return await public.public_slugs(session, job_ids)


# --- ingestion health (read-only, the admin console, P3-S8) --------------------------


async def ingestion_health(session: AsyncSession) -> dict[str, Any]:
    """Sources by kind and status, the newest run, the failing sources with their error,
    and how many jobs are open and were first seen in the last day and week."""
    now = datetime.now(UTC)
    by_kind = (
        await session.execute(
            select(
                JobSource.kind,
                JobSource.status,
                func.count(),
                func.max(JobSource.last_run_at),
            ).group_by(JobSource.kind, JobSource.status)
        )
    ).all()
    failing = (
        await session.execute(
            select(
                JobSource.kind, JobSource.board_token, JobSource.last_run_at, JobSource.last_error
            )
            .where(JobSource.status == "failing")
            .order_by(JobSource.last_run_at.desc().nulls_last())
            .limit(20)
        )
    ).all()
    open_jobs = await session.scalar(select(func.count()).where(Job.closed_at.is_(None)))
    day = await session.scalar(
        select(func.count()).where(Job.first_seen >= now - timedelta(days=1))
    )
    week = await session.scalar(
        select(func.count()).where(Job.first_seen >= now - timedelta(days=7))
    )
    closed_week = await session.scalar(
        select(func.count()).where(Job.closed_at >= now - timedelta(days=7))
    )
    return {
        "sources": [
            {"kind": k, "status": st, "count": int(n), "last_run_at": last}
            for k, st, n, last in by_kind
        ],
        "failing": [
            {"kind": k, "board_token": b, "last_run_at": last, "last_error": (e or "")[:500]}
            for k, b, last, e in failing
        ],
        "open_jobs": int(open_jobs or 0),
        "new_last_day": int(day or 0),
        "new_last_week": int(week or 0),
        "closed_last_week": int(closed_week or 0),
        "checked_at": now,
    }
