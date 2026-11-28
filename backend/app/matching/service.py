"""The public interface of the `matching` module.

Other modules call these functions and nothing else in this package. The
signatures are final (see ``app/contracts/README.md``). The funnel itself is in
``funnel.py``; this file only delegates.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import MatchRecord, MatchRunResult, MatchStatus, MatchTrigger
from app.matching import funnel, store


async def run_for_profile(
    session: AsyncSession, profile_id: uuid.UUID, trigger: MatchTrigger
) -> MatchRunResult:
    """Run the funnel for one person: find the jobs that fit them.

    Stores kept and ruled-out matches (updating existing rows and keeping the
    old version in ``match_history``) and one ``match_runs`` row. When nothing
    changed since the last run it does no work and returns ``skipped=True``.

    Raises ``NotFoundError`` when there is no such profile.
    """
    return await funnel.run_profile(session, profile_id, trigger)


async def run_for_job(
    session: AsyncSession, job_id: uuid.UUID, trigger: MatchTrigger
) -> MatchRunResult:
    """Run the funnel for one job: find the people who fit it.

    The same funnel with the job as the subject and profiles as the
    candidates. Only profiles the job's company may see are considered.

    Raises ``NotFoundError`` when there is no such job.
    """
    return await funnel.run_job(session, job_id, trigger)


async def list_matches(
    session: AsyncSession,
    profile_id: uuid.UUID,
    *,
    status: MatchStatus | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[MatchRecord]:
    """A person's stored matches, best first. ``status`` narrows to kept or ruled out."""
    return await store.list_for_profile(
        session, profile_id, status=status, limit=limit, offset=offset
    )
