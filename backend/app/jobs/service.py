"""The public interface of the `jobs` module.

Other modules call these functions and nothing else in this package. The
signatures are final (see ``app/contracts/README.md``); P1-S2 fills the bodies.
The store behind them (pgvector today) is hidden here on purpose.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import JobRecord, JobSearchFilters, JobSearchHit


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
    raise NotImplementedError("jobs.service.search is built in P1-S2")


async def count(session: AsyncSession, filters: JobSearchFilters | None = None) -> int:
    """How many jobs pass ``filters``. The funnel uses it for its stage counts."""
    raise NotImplementedError("jobs.service.count is built in P1-S2")


async def get(session: AsyncSession, job_id: uuid.UUID) -> JobRecord:
    """One job, open or closed. Raises ``NotFoundError`` when there is none."""
    raise NotImplementedError("jobs.service.get is built in P1-S2")


async def get_many(session: AsyncSession, job_ids: Sequence[uuid.UUID]) -> list[JobRecord]:
    """Jobs by id, in the order asked for. Ids with no job are left out."""
    raise NotImplementedError("jobs.service.get_many is built in P1-S2")
