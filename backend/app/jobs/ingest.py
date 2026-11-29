"""Ingestion: fetch a board, upsert its postings, close the gone ones, enrich, embed.

One board is one ``ingest_runs`` row. A board that fails marks its source
``failing`` and records the error; the run carries on with the next board.

Lifecycle: a posting is upserted by ``(source, external id)``. Each run it is
missing from its board adds one to ``missed_runs``; at two it is closed. A
closed posting that comes back is reopened. The same posting seen on a second
board (same company, title, places and text) is stored as a duplicate that
points at the first; search shows only the first.

These functions commit: they are the body of a task or a command, not a
service call.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import JobSourceStatus
from app.core.db import session_scope
from app.jobs import embedding, work_mode_rule
from app.jobs.connectors import BoardNotFoundError, HttpConnector, RawPosting, connector_for
from app.jobs.convert import (
    apply_enrichment,
    company_data,
    copy_structured,
    dedupe_key,
    posting_from_row,
    posting_hash,
)
from app.jobs.enrich import PROMPT_VERSION, enrich_posting
from app.jobs.enrich import PURPOSE as ENRICH_PURPOSE
from app.jobs.models import Company, IngestRun, Job, JobSource
from app.jobs.settings import get_jobs_settings
from app.llm import LlmError, StructuredOutputError

logger = logging.getLogger(__name__)

CLOSE_AFTER_MISSES = 2
# Stored as enrichment_version when a posting could not be enriched for a lasting reason.
FAILED_VERSION = f"{PROMPT_VERSION}:failed"


@dataclass
class BoardResult:
    source_id: str
    board: str
    fetched: int = 0
    new: int = 0
    changed: int = 0
    reopened: int = 0
    closed: int = 0
    duplicates: int = 0
    enriched: int = 0
    enrich_failed: int = 0
    embedded: int = 0
    error: str | None = None
    seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class RefreshOptions:
    enrich: bool = True
    embed: bool = True
    enrich_concurrency: int = 16
    now: datetime | None = None
    _gate: asyncio.Semaphore | None = field(default=None, repr=False)

    @property
    def gate(self) -> asyncio.Semaphore:
        if self._gate is None:
            self._gate = asyncio.Semaphore(self.enrich_concurrency)
        return self._gate


def _usable(postings: Sequence[RawPosting]) -> list[RawPosting]:
    seen: set[str] = set()
    out: list[RawPosting] = []
    for posting in postings:
        if not posting.external_id or not posting.title or not posting.description.strip():
            continue
        if posting.external_id in seen:
            continue
        seen.add(posting.external_id)
        out.append(posting)
    return out


def _write_posting(job: Job, posting: RawPosting, digest: str) -> None:
    job.title = posting.title[:500]
    job.description = posting.description
    job.locations = list(posting.locations)
    job.source_facts = {**posting.facts(), "locations": list(posting.locations)}
    job.content_hash = digest


async def apply_postings(
    session: AsyncSession,
    source: JobSource,
    postings: Sequence[RawPosting],
    *,
    now: datetime,
    result: BoardResult,
) -> list[Job]:
    """Upsert, reopen and close. Returns the jobs whose structured fields need filling."""
    postings = _usable(postings)
    result.fetched = len(postings)
    existing = {
        job.external_id: job
        for job in (await session.scalars(select(Job).where(Job.source_id == source.id))).all()
    }
    seen: set[str] = set()
    for posting in postings:
        seen.add(posting.external_id)
        digest = posting_hash(posting)
        job = existing.get(posting.external_id)
        if job is None:
            job = Job(
                company_id=source.company_id,
                source_id=source.id,
                external_id=posting.external_id,
                first_seen=now,
                last_seen=now,
                skills=[],
                country_codes=[],
            )
            _write_posting(job, posting, digest)
            job.dedupe_key = dedupe_key(source.company_id, posting)
            session.add(job)
            existing[posting.external_id] = job
            result.new += 1
        else:
            if job.closed_at is not None:
                job.closed_at = None
                result.reopened += 1
            if job.content_hash != digest:
                _write_posting(job, posting, digest)
                job.dedupe_key = dedupe_key(source.company_id, posting)
                result.changed += 1
            job.last_seen = now
            job.missed_runs = 0
        job.url = posting.url
        job.posted_at = posting.posted_at or job.posted_at

    closing: list[Job] = []
    for external_id, job in existing.items():
        if external_id in seen or job.closed_at is not None:
            continue
        job.missed_runs = (job.missed_runs or 0) + 1
        if job.missed_runs >= CLOSE_AFTER_MISSES:
            job.closed_at = now
            closing.append(job)
    result.closed = len(closing)
    await session.flush()
    for job in closing:
        await _promote_duplicate(session, job)
    await _link_duplicates(session, [existing[e] for e in seen], result)
    await session.flush()
    return [
        job
        for job in existing.values()
        if job.closed_at is None and job.duplicate_of is None and needs_enrichment(job)
    ]


def needs_enrichment(job: Job) -> bool:
    """New and changed postings only (B32, L2).

    A new prompt version does not re-enrich the index: an unchanged posting
    keeps the fields an earlier version gave it. A posting that failed for a
    lasting reason under an earlier version is tried once more.
    """
    if job.enriched_hash != job.content_hash or job.enrichment_version is None:
        return True
    failed_before = job.enrichment_version.endswith(":failed")
    return failed_before and job.enrichment_version != FAILED_VERSION


async def _link_duplicates(session: AsyncSession, jobs: list[Job], result: BoardResult) -> None:
    """Point a posting at an open job elsewhere with the same dedupe key, if one exists."""
    keys = {job.dedupe_key for job in jobs if job.dedupe_key}
    if not keys:
        return
    company_ids = {job.company_id for job in jobs}
    rows = (
        await session.scalars(
            select(Job)
            .where(
                Job.dedupe_key.in_(keys),
                Job.company_id.in_(company_ids),
                Job.closed_at.is_(None),
                Job.duplicate_of.is_(None),
            )
            .order_by(Job.first_seen, Job.id)
        )
    ).all()
    canonical: dict[tuple[object, str | None], Job] = {}
    for row in rows:
        canonical.setdefault((row.company_id, row.dedupe_key), row)
    for job in jobs:
        first = canonical.get((job.company_id, job.dedupe_key))
        if first is None or first.id == job.id:
            if job.duplicate_of is not None:  # its text changed away from the original
                job.duplicate_of = None
            continue
        if job.duplicate_of != first.id:
            job.duplicate_of = first.id
            result.duplicates += 1


async def _promote_duplicate(session: AsyncSession, closed: Job) -> None:
    """When an original closes, its oldest open copy becomes the original."""
    copies = (
        await session.scalars(
            select(Job)
            .where(Job.duplicate_of == closed.id, Job.closed_at.is_(None))
            .order_by(Job.first_seen, Job.id)
        )
    ).all()
    if not copies:
        return
    heir, rest = copies[0], copies[1:]
    heir.duplicate_of = None
    for job in rest:
        job.duplicate_of = heir.id


async def sync_duplicates(session: AsyncSession, jobs: Sequence[Job]) -> None:
    """Give each duplicate the structured fields and vector of its original."""
    pending = [j for j in jobs if j.duplicate_of is not None and j.enriched_hash != j.content_hash]
    if not pending:
        return
    originals = {
        job.id: job
        for job in (
            await session.scalars(select(Job).where(Job.id.in_({j.duplicate_of for j in pending})))
        ).all()
    }
    for job in pending:
        original = originals.get(job.duplicate_of)  # type: ignore[arg-type]
        if original is not None and original.enriched_hash is not None:
            copy_structured(job, original)


async def enrich_jobs(
    session: AsyncSession,
    source: JobSource,
    company: Company,
    jobs: Sequence[Job],
    *,
    options: RefreshOptions,
    result: BoardResult,
) -> list[Job]:
    """Fill the structured fields of ``jobs``, committing every few dozen."""
    done: list[Job] = []
    company_view = company_data(company)

    async def one(job: Job) -> None:
        posting = posting_from_row(job, source)
        async with options.gate:
            try:
                data = await enrich_posting(posting, company_view)
            except (LlmError, StructuredOutputError) as exc:
                permanent = isinstance(exc, StructuredOutputError) or not exc.retryable
                logger.warning(
                    "enrichment failed",
                    extra={"job_id": str(job.id), "permanent": permanent, "error": str(exc)[:300]},
                )
                result.enrich_failed += 1
                if permanent:
                    # The same input would fail the same way (a refused prompt, a cut-off
                    # reply): do not pay for it again until the posting itself changes.
                    job.enriched_hash = job.content_hash
                    job.enrichment_version = FAILED_VERSION
                work_mode_rule.apply_to_job(job)  # a plain statement still counts
                return
        apply_enrichment(job, data)
        # The deterministic rule fills what enrichment left unknown (P1-S8, P2-S8).
        work_mode_rule.apply_to_job(job)
        job.enriched_hash = job.content_hash
        job.enrichment_version = PROMPT_VERSION
        done.append(job)
        result.enriched += 1

    batch = 64
    for start in range(0, len(jobs), batch):
        if await over_budget(session):
            result.error = "enrichment budget reached; the rest is enriched next run"
            break
        await asyncio.gather(*(one(job) for job in jobs[start : start + batch]))
        await session.commit()
    return done


async def over_budget(session: AsyncSession) -> bool:
    budget = get_jobs_settings().enrich_budget_usd
    if budget is None:
        return False
    spent, _ = await llm.recorded_spend(session, purpose=ENRICH_PURPOSE)
    return float(spent or 0) >= budget


async def refresh_source(
    source_id: object,
    *,
    options: RefreshOptions | None = None,
    connector: HttpConnector | None = None,
) -> BoardResult:
    """Run one board end to end in its own sessions. Never raises for a board failure."""
    options = options or RefreshOptions()
    now = options.now or datetime.now(UTC)
    started = time.perf_counter()
    async with session_scope() as session:
        source = await session.get(JobSource, source_id)
        if source is None:
            raise ValueError(f"no job source {source_id}")
        company = await session.get(Company, source.company_id)
        assert company is not None
        result = BoardResult(source_id=str(source.id), board=f"{source.kind}:{source.board_token}")
        run = IngestRun(source_id=source.id, started_at=now)
        session.add(run)
        await session.commit()

        own = connector is None
        conn = connector or connector_for(source.kind)
        try:
            postings = await conn.fetch(source.board_token or "")
        except Exception as exc:  # any board failure: record it and move on
            message = "board not found (404)" if isinstance(exc, BoardNotFoundError) else repr(exc)
            result.error = message[:1000]
            source.status = JobSourceStatus.FAILING.value
            source.last_error = result.error
            source.last_run_at = now
            run.finished_at = datetime.now(UTC)
            run.error = result.error
            result.seconds = time.perf_counter() - started
            logger.warning("board failed", extra={"board": result.board, "error": result.error})
            return result
        finally:
            if own:
                await conn.aclose()

        to_enrich = await apply_postings(session, source, postings, now=now, result=result)
        await session.commit()
        enriched: list[Job] = []
        if options.enrich and to_enrich:
            enriched = await enrich_jobs(
                session, source, company, to_enrich, options=options, result=result
            )
        if options.embed and enriched:
            result.embedded = await embedding.embed_jobs(session, enriched)
            await session.commit()
        board_jobs = (await session.scalars(select(Job).where(Job.source_id == source.id))).all()
        await sync_duplicates(session, board_jobs)

        source.status = JobSourceStatus.ACTIVE.value
        source.last_error = None
        source.last_run_at = now
        run.finished_at = datetime.now(UTC)
        run.fetched = result.fetched
        run.upserted = result.new + result.changed + result.reopened
        run.closed = result.closed
        if result.enrich_failed:
            run.error = f"{result.enrich_failed} postings could not be enriched; retried next run"
        result.seconds = time.perf_counter() - started
        logger.info("board done", extra=result.as_dict())
        return result


async def refresh_all(
    *,
    options: RefreshOptions | None = None,
    board_concurrency: int | None = None,
    only: Sequence[str] | None = None,
) -> list[BoardResult]:
    """Refresh every active or failing source (paused ones are skipped)."""
    options = options or RefreshOptions()
    settings = get_jobs_settings()
    async with session_scope() as session:
        query = select(JobSource.id, JobSource.kind, JobSource.board_token).where(
            JobSource.status != JobSourceStatus.PAUSED.value, JobSource.kind != "hosted"
        )
        rows = (await session.execute(query)).all()
    ids = [r.id for r in rows if not only or f"{r.kind}:{r.board_token}" in only]
    gate = asyncio.Semaphore(board_concurrency or settings.board_concurrency)

    async def one(source_id: object) -> BoardResult:
        async with gate:
            return await refresh_source(source_id, options=options)

    return list(await asyncio.gather(*(one(i) for i in ids)))


async def mark_paused(session: AsyncSession, source_ids: Sequence[object]) -> None:
    await session.execute(
        update(JobSource)
        .where(JobSource.id.in_(source_ids))
        .values(status=JobSourceStatus.PAUSED.value)
    )
