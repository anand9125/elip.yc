"""Job vectors: embed changed jobs, and backfill every open job without one.

Every vector is embedded from ``contracts.job_embedding_text`` through the
gateway's bulk lane and stored with the model, version, dimension and the hash
of the embedded text (decisions B12, B13). A job is re-embedded only when that
text changes or the configured model changes.

The backfill reads ``EMBEDDING_URL`` like everything else, so pointing it at a
GPU server needs no code change::

    EMBEDDING_URL=https://gpu-host:8080 uv run python -m app.jobs.cli embed-backfill
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import content_hash, job_embedding_text
from app.jobs.convert import job_data
from app.jobs.models import Company, Job, JobSource
from app.jobs.settings import get_jobs_settings
from app.llm import EmbeddingError, EmbeddingInputError

logger = logging.getLogger(__name__)

PURPOSE = "jobs.embed"


def _current(job: Job, spec: llm.EmbeddingSpec, digest: str) -> bool:
    return (
        job.embedding is not None
        and job.embedding_model == spec.model
        and job.embedding_version == spec.version
        and job.embedding_hash == digest
    )


async def embed_jobs(
    session: AsyncSession, jobs: Sequence[Job], *, batch: int | None = None
) -> int:
    """Embed the jobs whose text or model changed. Returns how many were embedded.

    An embedding server that is down is logged, not raised: those jobs keep
    no current vector and the backfill picks them up.
    """
    if not jobs:
        return 0
    spec = llm.embedding_spec()
    batch = batch or get_jobs_settings().embed_batch
    companies = {
        c.id: c
        for c in (
            await session.scalars(
                select(Company).where(Company.id.in_({j.company_id for j in jobs}))
            )
        ).all()
    }
    sources = {
        s.id: s
        for s in (
            await session.scalars(
                select(JobSource).where(
                    JobSource.id.in_({j.source_id for j in jobs if j.source_id})
                )
            )
        ).all()
    }
    todo: list[tuple[Job, str, str]] = []
    for job in jobs:
        text = job_embedding_text(
            job_data(job, companies[job.company_id], sources.get(job.source_id))  # type: ignore[arg-type]
        )
        digest = content_hash(text)
        if not _current(job, spec, digest):
            todo.append((job, text, digest))

    done = 0
    for start in range(0, len(todo), batch):
        chunk = todo[start : start + batch]
        try:
            vectors: list[list[float] | None] = list(
                await llm.embed(
                    [t for _, t, _ in chunk], kind="document", lane="bulk", purpose=PURPOSE
                )
            )
        except EmbeddingInputError as exc:
            vectors = exc.vectors
        except EmbeddingError as exc:
            logger.warning(
                "embedding failed; left for the backfill", extra={"error": str(exc)[:300]}
            )
            return done
        for (job, _, digest), vector in zip(chunk, vectors, strict=True):
            if vector is None:
                continue
            job.embedding = vector
            job.embedding_model = spec.model
            job.embedding_version = spec.version
            job.embedding_dim = spec.dim
            job.embedding_hash = digest
            done += 1
        await session.flush()
    return done


def _missing(spec: llm.EmbeddingSpec):  # type: ignore[no-untyped-def]
    return (
        Job.closed_at.is_(None),
        Job.duplicate_of.is_(None),
        Job.enriched_hash.is_not(None),
        or_(
            Job.embedding.is_(None),
            Job.embedding_model.is_distinct_from(spec.model),
            Job.embedding_version.is_distinct_from(spec.version),
        ),
    )


async def count_missing(session: AsyncSession) -> int:
    spec = llm.embedding_spec()
    return int(
        await session.scalar(select(func.count()).select_from(Job).where(*_missing(spec))) or 0
    )


@dataclass
class BackfillResult:
    embedded: int = 0
    batches: int = 0
    remaining: int = 0
    seconds: float = 0.0
    stopped: str | None = None

    @property
    def per_minute(self) -> float:
        return self.embedded / self.seconds * 60 if self.seconds else 0.0


async def backfill(
    session: AsyncSession,
    *,
    limit: int | None = None,
    batch: int | None = None,
    order: str = "id",
) -> BackfillResult:
    """Embed open jobs that have no vector for the current model, batch by batch.

    Resumable: each batch is committed, and the next run starts from whatever
    is still missing. ``limit`` caps how many are embedded in this call.
    ``order="spread"`` takes jobs in a hash order instead of by id, so a
    small sample covers many companies.
    """
    spec = llm.embedding_spec()
    batch = batch or get_jobs_settings().embed_batch
    result = BackfillResult()
    started = time.perf_counter()
    last_id = None
    while limit is None or result.embedded < limit:
        size = batch if limit is None else min(batch, limit - result.embedded)
        query = select(Job).where(*_missing(spec))
        if order == "spread":
            query = query.order_by(func.md5(cast(Job.id, Text)))
        else:
            if last_id is not None:
                query = query.where(Job.id > last_id)
            query = query.order_by(Job.id)
        jobs = list((await session.scalars(query.limit(size))).all())
        if not jobs:
            break
        last_id = jobs[-1].id
        embedded = await embed_jobs(session, jobs, batch=size)
        await session.commit()
        result.batches += 1
        result.embedded += embedded
        if embedded == 0:
            result.stopped = "the embedding server did not return vectors; see the log"
            break
        logger.info(
            "backfill batch",
            extra={"embedded": result.embedded, "rate_per_min": round(result.per_minute, 1)},
        )
        result.seconds = time.perf_counter() - started
    result.seconds = time.perf_counter() - started
    result.remaining = await count_missing(session)
    return result
