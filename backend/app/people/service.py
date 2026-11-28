"""The public interface of the `people` module.

Other modules call these functions and nothing else in this package. The
signatures are final (see ``app/contracts/README.md``); P1-S3 fills the bodies.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    CompanyProfileView,
    PreferenceRecord,
    ProfileRecord,
    ProfileSearchFilters,
    ProfileSearchHit,
)


async def get_profile(session: AsyncSession, profile_id: uuid.UUID) -> ProfileRecord:
    """The full profile, contact details included, as its owner sees it.

    For the person's own screens and for matching on their behalf. Never pass
    the result to a company: use :func:`get_profile_for_company`.

    Raises ``NotFoundError`` when there is no such profile.
    """
    raise NotImplementedError("people.service.get_profile is built in P1-S3")


async def get_profile_for_user(session: AsyncSession, user_id: uuid.UUID) -> ProfileRecord | None:
    """The profile that belongs to a user, or None when they have not made one."""
    raise NotImplementedError("people.service.get_profile_for_user is built in P1-S3")


async def get_profile_for_company(
    session: AsyncSession, profile_id: uuid.UUID, organization_id: uuid.UUID
) -> CompanyProfileView | None:
    """The profile as one company may see it, or None when it may not see it.

    Returns None when the profile does not exist, is hidden, or has an
    employer block on the organization's domain. The view never contains
    contact details. This is the only way anything about a candidate reaches
    a company.
    """
    raise NotImplementedError("people.service.get_profile_for_company is built in P1-S3")


async def list_active_preferences(
    session: AsyncSession, profile_id: uuid.UUID
) -> list[PreferenceRecord]:
    """The person's current dealbreakers and preferences (``active`` rows only),
    dealbreakers first, then by creation time."""
    raise NotImplementedError("people.service.list_active_preferences is built in P1-S3")


async def list_blocked_domains(session: AsyncSession, profile_id: uuid.UUID) -> list[str]:
    """Company domains (lower case) this person has hidden their profile from.

    Matching passes them to ``JobSearchFilters.exclude_company_domains``.
    """
    raise NotImplementedError("people.service.list_blocked_domains is built in P1-S3")


async def search_profiles(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    query: str | None = None,
    embedding: list[float] | None = None,
    filters: ProfileSearchFilters | None = None,
    limit: int = 50,
) -> list[ProfileSearchHit]:
    """Profiles for a company-side search, best first.

    Applies visibility and employer blocks for ``organization_id`` before
    anything else, so hidden and blocked profiles are never returned. Pass
    ``embedding`` (a 768-dimension query vector) or ``query`` (text, embedded
    here on the interactive lane); with neither, results are filtered only.
    """
    raise NotImplementedError("people.service.search_profiles is built in P1-S3")
