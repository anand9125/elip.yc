"""The public interface of the `people` module.

Other modules call these functions and nothing else in this package. Every
function takes the caller's session and never commits.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import (
    CompanyProfileView,
    PreferenceData,
    PreferenceRecord,
    ProfileRecord,
    ProfileSearchFilters,
    ProfileSearchHit,
)
from app.core.errors import BadRequestError
from app.llm import EmbedKind, EmbedLane
from app.people import preferences as _preferences
from app.people import privacy, profiles
from app.people.models import Profile

SEARCH_MAX_LIMIT = 200


async def get_profile(session: AsyncSession, profile_id: uuid.UUID) -> ProfileRecord:
    """The full profile, contact details included, as its owner sees it.

    For the person's own screens and for matching on their behalf. Never pass
    the result to a company: use :func:`get_profile_for_company`.

    Raises ``NotFoundError`` when there is no such profile.
    """
    row = await profiles.get_row(session, profile_id)
    return await profiles.to_record(session, row)


async def get_profile_for_user(session: AsyncSession, user_id: uuid.UUID) -> ProfileRecord | None:
    """The profile that belongs to a user, or None when they have not made one."""
    row = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    return None if row is None else await profiles.to_record(session, row)


async def get_profile_for_company(
    session: AsyncSession, profile_id: uuid.UUID, organization_id: uuid.UUID
) -> CompanyProfileView | None:
    """The profile as one company may see it, or None when it may not see it.

    Returns None when the profile does not exist, is hidden, or has an
    employer block on the organization's domain. The view never contains
    contact details. This is the only way anything about a candidate reaches
    a company.
    """
    row = await session.scalar(
        select(Profile).where(Profile.id == profile_id, privacy.visible_to(organization_id))
    )
    if row is None:
        return None
    return privacy.company_view(await profiles.to_record(session, row))


async def list_active_preferences(
    session: AsyncSession, profile_id: uuid.UUID
) -> list[PreferenceRecord]:
    """The person's current dealbreakers and preferences (``active`` rows only),
    dealbreakers first, then by creation time."""
    return await _preferences.list_for_profile(session, profile_id)


async def list_blocked_domains(session: AsyncSession, profile_id: uuid.UUID) -> list[str]:
    """Company domains (lower case) this person has hidden their profile from.

    Matching passes them to ``JobSearchFilters.exclude_company_domains``.
    """
    return await privacy.list_blocks(session, profile_id)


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
    if limit < 1 or limit > SEARCH_MAX_LIMIT:
        raise BadRequestError(f"limit must be between 1 and {SEARCH_MAX_LIMIT}.")
    filters = filters or ProfileSearchFilters()
    if embedding is None and query and query.strip():
        [embedding] = await llm.embed(
            [query.strip()],
            EmbedKind.QUERY,
            EmbedLane.INTERACTIVE,
            purpose="people.search",
            task=llm.PEOPLE_SEARCH_TASK,
        )

    conditions = [privacy.visible_to(organization_id)]
    if filters.countries:
        conditions.append(Profile.country.in_(filters.countries))
    if filters.seniorities:
        conditions.append(Profile.seniority.in_([s.value for s in filters.seniorities]))
    if filters.min_years_experience is not None:
        conditions.append(Profile.years_experience >= filters.min_years_experience)
    if filters.exclude_profile_ids:
        conditions.append(Profile.id.not_in(filters.exclude_profile_ids))

    if embedding is None:
        rows = await session.scalars(
            select(Profile)
            .where(*conditions)
            .order_by(Profile.updated_at.desc(), Profile.id)
            .limit(limit)
        )
        return [
            ProfileSearchHit(
                profile=privacy.company_view(await profiles.to_record(session, row)), score=0.0
            )
            for row in rows
        ]

    spec = llm.embedding_spec()
    if len(embedding) != spec.dim:
        raise BadRequestError(f"The query vector must have {spec.dim} dimensions.")
    # Only vectors from the same model and version are comparable (B12).
    conditions += [
        Profile.embedding.is_not(None),
        Profile.embedding_model == spec.model,
        Profile.embedding_version == spec.version,
    ]
    distance = Profile.embedding.cosine_distance(embedding)
    results = (
        await session.execute(
            select(Profile, distance.label("distance"))
            .where(*conditions)
            .order_by(distance, Profile.id)
            .limit(limit)
        )
    ).all()
    hits: list[ProfileSearchHit] = []
    for row, dist in results:
        similarity = 1.0 - float(dist)
        view = privacy.company_view(await profiles.to_record(session, row))
        hits.append(ProfileSearchHit(profile=view, score=similarity, vector_score=similarity))
    return hits


async def create_preference(
    session: AsyncSession,
    profile_id: uuid.UUID,
    data: PreferenceData,
    *,
    source_message_id: uuid.UUID | None = None,
) -> PreferenceRecord:
    """Add a dealbreaker or preference. A dealbreaker's weight is stored as 1.0."""
    return await _preferences.create(session, profile_id, data, source_message_id=source_message_id)


async def replace_preference(
    session: AsyncSession,
    profile_id: uuid.UUID,
    preference_id: uuid.UUID,
    data: PreferenceData,
    *,
    source_message_id: uuid.UUID | None = None,
) -> PreferenceRecord:
    """Change a preference: the old row is closed and its ``superseded_by``
    points at the new row, which is returned. Nothing is overwritten.

    Raises ``NotFoundError`` when the row is not this profile's and
    ``ConflictError`` when it is already closed.
    """
    return await _preferences.replace(
        session, profile_id, preference_id, data, source_message_id=source_message_id
    )


async def close_preference(
    session: AsyncSession, profile_id: uuid.UUID, preference_id: uuid.UUID
) -> PreferenceRecord:
    """Close a preference with no replacement (the person dropped it).

    Raises ``NotFoundError`` when the row is not this profile's and
    ``ConflictError`` when it is already closed.
    """
    return await _preferences.close(session, profile_id, preference_id)
