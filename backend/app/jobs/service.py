"""The public interface of the `jobs` module.

Other modules call these functions and nothing else in this package. The
store behind them (pgvector today) is hidden here on purpose.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import JobRecord, JobSearchFilters, JobSearchHit
from app.core.errors import NotFoundError
from app.jobs.convert import job_record
from app.jobs.models import Company, Job, JobSource
from app.jobs.search import LEG_DEPTH, MAX_LIMIT, filter_clauses, fuse, text_leg, vector_leg

logger = logging.getLogger(__name__)


async def _records(
    session: AsyncSession, job_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, JobRecord]:
    if not job_ids:
        return {}
    rows = (
        await session.execute(
            select(Job, Company, JobSource)
            .join(Company, Company.id == Job.company_id)
            .outerjoin(JobSource, JobSource.id == Job.source_id)
            .where(Job.id.in_(list(job_ids)))
        )
    ).all()
    return {job.id: job_record(job, company, source) for job, company, source in rows}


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
        records = await _records(session, ids)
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
        rows = (await session.execute(text_leg(query, where, depth))).all()
        legs["text"] = [(r.id, float(r.score)) for r in rows]

    fused = fuse(legs)[offset : offset + limit]
    records = await _records(session, [i for i, _, _ in fused])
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
    records = await _records(session, [job_id])
    if job_id not in records:
        raise NotFoundError(f"No job {job_id}.")
    return records[job_id]


async def get_many(session: AsyncSession, job_ids: Sequence[uuid.UUID]) -> list[JobRecord]:
    """Jobs by id, in the order asked for. Ids with no job are left out."""
    records = await _records(session, job_ids)
    return [records[i] for i in job_ids if i in records]
