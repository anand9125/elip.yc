"""What the funnel reads from other modules, behind one small interface.

The funnel calls ``jobs.service`` and ``people.service`` and nothing else. This
file names exactly the functions it uses, so a test (or a measurement run)
can swap in a fixture-backed implementation with :func:`use_sources` without
the module code ever touching another module's tables.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    JobRecord,
    JobSearchFilters,
    JobSearchHit,
    PreferenceRecord,
    ProfileRecord,
    ProfileSearchFilters,
    ProfileSearchHit,
)


class MatchSources(Protocol):
    """The slice of ``jobs.service`` and ``people.service`` the funnel uses."""

    async def search_jobs(
        self,
        session: AsyncSession,
        *,
        query: str | None = None,
        embedding: list[float] | None = None,
        filters: JobSearchFilters | None = None,
        limit: int = 50,
    ) -> list[JobSearchHit]: ...

    async def count_jobs(self, session: AsyncSession, filters: JobSearchFilters) -> int: ...

    async def get_job(self, session: AsyncSession, job_id: uuid.UUID) -> JobRecord: ...

    async def get_jobs(
        self, session: AsyncSession, job_ids: Sequence[uuid.UUID]
    ) -> list[JobRecord]: ...

    async def get_profile(self, session: AsyncSession, profile_id: uuid.UUID) -> ProfileRecord: ...

    async def list_active_preferences(
        self, session: AsyncSession, profile_id: uuid.UUID
    ) -> list[PreferenceRecord]: ...

    async def list_blocked_domains(
        self, session: AsyncSession, profile_id: uuid.UUID
    ) -> list[str]: ...

    async def search_profiles(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        filters: ProfileSearchFilters | None = None,
        limit: int = 50,
    ) -> list[ProfileSearchHit]: ...

    async def organization_for_company(
        self, session: AsyncSession, company_id: uuid.UUID
    ) -> uuid.UUID | None: ...


class ServiceSources:
    """The real thing: straight through to the two modules' ``service.py``."""

    async def search_jobs(
        self,
        session: AsyncSession,
        *,
        query: str | None = None,
        embedding: list[float] | None = None,
        filters: JobSearchFilters | None = None,
        limit: int = 50,
    ) -> list[JobSearchHit]:
        from app.jobs import service as jobs

        return await jobs.search(
            session, query=query, embedding=embedding, filters=filters, limit=limit
        )

    async def count_jobs(self, session: AsyncSession, filters: JobSearchFilters) -> int:
        from app.jobs import service as jobs

        return await jobs.count(session, filters)

    async def get_job(self, session: AsyncSession, job_id: uuid.UUID) -> JobRecord:
        from app.jobs import service as jobs

        return await jobs.get(session, job_id)

    async def get_jobs(
        self, session: AsyncSession, job_ids: Sequence[uuid.UUID]
    ) -> list[JobRecord]:
        from app.jobs import service as jobs

        return await jobs.get_many(session, job_ids)

    async def get_profile(self, session: AsyncSession, profile_id: uuid.UUID) -> ProfileRecord:
        from app.people import service as people

        return await people.get_profile(session, profile_id)

    async def list_active_preferences(
        self, session: AsyncSession, profile_id: uuid.UUID
    ) -> list[PreferenceRecord]:
        from app.people import service as people

        return await people.list_active_preferences(session, profile_id)

    async def list_blocked_domains(self, session: AsyncSession, profile_id: uuid.UUID) -> list[str]:
        from app.people import service as people

        return await people.list_blocked_domains(session, profile_id)

    async def search_profiles(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        filters: ProfileSearchFilters | None = None,
        limit: int = 50,
    ) -> list[ProfileSearchHit]:
        from app.people import service as people

        return await people.search_profiles(
            session, organization_id=organization_id, query=query, filters=filters, limit=limit
        )

    async def organization_for_company(
        self, session: AsyncSession, company_id: uuid.UUID
    ) -> uuid.UUID | None:
        from app.companies import service as companies

        return await companies.organization_for_company(session, company_id)


_sources: MatchSources = ServiceSources()


def get_sources() -> MatchSources:
    return _sources


def set_sources(sources: MatchSources | None) -> None:
    """Replace the sources (``None`` restores the real services)."""
    global _sources
    _sources = sources if sources is not None else ServiceSources()


@contextmanager
def use_sources(sources: MatchSources) -> Iterator[None]:
    previous = _sources
    set_sources(sources)
    try:
        yield
    finally:
        set_sources(previous)
