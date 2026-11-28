"""The public interface of the `people` module.

Other modules call these functions and nothing else in this package. Every
function takes the caller's session and never commits.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import (
    CompanyProfileView,
    PreferenceData,
    PreferenceRecord,
    ProfileRecord,
    ProfileSearchFilters,
    ProfileSearchHit,
    ProfileVisibility,
)
from app.core import userdata
from app.core.errors import BadRequestError, NotFoundError
from app.llm import EmbedKind, EmbedLane
from app.people import preferences as _preferences
from app.people import privacy, profiles
from app.people.models import (
    EmployerBlock,
    Preference,
    Profile,
    ProfileEducation,
    ProfileExperience,
    ProfileSkill,
    Resume,
)

SEARCH_MAX_LIMIT = 200


@dataclass(frozen=True)
class PrimaryResume:
    id: uuid.UUID
    file_name: str | None
    parsed_text: str | None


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


# --- privacy settings (used by the agent's tools) -----------------------------------


async def set_visibility(
    session: AsyncSession, profile_id: uuid.UUID, visibility: ProfileVisibility
) -> None:
    """Who may see the profile. Raises ``NotFoundError`` when there is no such profile."""
    await privacy.set_visibility(session, profile_id, visibility)


async def add_block(session: AsyncSession, profile_id: uuid.UUID, domain: str) -> list[str]:
    """Hide the profile from a company domain. Returns every blocked domain afterwards."""
    await privacy.add_block(session, profile_id, domain)
    return await privacy.list_blocks(session, profile_id)


async def remove_block(session: AsyncSession, profile_id: uuid.UUID, domain: str) -> list[str]:
    """Lift a block. Raises ``NotFoundError`` when there was none. Returns the rest."""
    await privacy.remove_block(session, profile_id, domain)
    return await privacy.list_blocks(session, profile_id)


# --- resumes ------------------------------------------------------------------------


async def get_primary_resume(session: AsyncSession, profile_id: uuid.UUID) -> PrimaryResume | None:
    """The person's primary resume (id and extracted text), or None when there is none."""
    row = await session.scalar(
        select(Resume)
        .where(Resume.profile_id == profile_id, Resume.is_primary.is_(True))
        .order_by(Resume.created_at.desc())
        .limit(1)
    )
    if row is None:
        return None
    return PrimaryResume(id=row.id, file_name=row.file_name, parsed_text=row.parsed_text)


async def get_primary_resume_file(
    session: AsyncSession, profile_id: uuid.UUID
) -> tuple[bytes, str, str] | None:
    """The primary resume's file as ``(bytes, file name, content type)`` (P3-S8), or
    None when there is no primary resume or its file is missing."""
    from app.core.files import get_file_store

    row = await session.scalar(
        select(Resume)
        .where(Resume.profile_id == profile_id, Resume.is_primary.is_(True))
        .order_by(Resume.created_at.desc())
        .limit(1)
    )
    if row is None or not row.file_key:
        return None
    name = row.file_name or "resume.pdf"
    content_type = row.content_type or (
        "application/pdf" if name.lower().endswith(".pdf") else "application/octet-stream"
    )
    try:
        data = await get_file_store().get(row.file_key)
    except NotFoundError:
        return None
    return data, name, content_type


async def get_primary_resume_text(session: AsyncSession, profile_id: uuid.UUID) -> str | None:
    """The extracted text of the primary resume, or None when there is none or no text."""
    resume = await get_primary_resume(session, profile_id)
    return resume.parsed_text if resume else None


# --- paging through profiles (the digest scheduler) ---------------------------------


async def page_profile_countries(
    session: AsyncSession, *, after: uuid.UUID | None = None, limit: int = 500
) -> list[tuple[uuid.UUID, str | None]]:
    """``(profile id, country)`` pairs in id order, ``limit`` at a time after ``after``."""
    query = select(Profile.id, Profile.country).order_by(Profile.id).limit(max(1, limit))
    if after is not None:
        query = query.where(Profile.id > after)
    return [(pid, country) for pid, country in (await session.execute(query)).all()]


# --- export and delete (B37) --------------------------------------------------------


async def _profile_ids(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    return list(await session.scalars(select(Profile.id).where(Profile.user_id == user_id)))


async def profile_ids_for_user(session: AsyncSession, user_id: uuid.UUID) -> list[uuid.UUID]:
    """The person's profile ids (one today)."""
    return await _profile_ids(session, user_id)


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """``profile``, ``resumes``, ``preferences`` (closed ones too) and ``employer_blocks``."""
    profile = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if profile is None:
        return {"profile": None, "resumes": [], "preferences": [], "employer_blocks": []}
    pid = profile.id
    record = await get_profile(session, pid)
    return {
        "profile": {
            "record": record.model_dump(mode="json"),
            "row": userdata.row(profile),
            "experiences": await userdata.rows(
                session, select(ProfileExperience).where(ProfileExperience.profile_id == pid)
            ),
            "education": await userdata.rows(
                session, select(ProfileEducation).where(ProfileEducation.profile_id == pid)
            ),
            "skills": await userdata.rows(
                session, select(ProfileSkill).where(ProfileSkill.profile_id == pid)
            ),
        },
        "resumes": await userdata.rows(
            session, select(Resume).where(Resume.profile_id == pid).order_by(Resume.created_at)
        ),
        "preferences": await userdata.rows(
            session,
            select(Preference).where(Preference.profile_id == pid).order_by(Preference.created_at),
        ),
        "employer_blocks": await userdata.rows(
            session, select(EmployerBlock).where(EmployerBlock.profile_id == pid)
        ),
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    """Delete the profile and everything under it. Returns the resume files and folder."""
    out = userdata.Deletion()
    pids = await _profile_ids(session, user_id)
    if not pids:
        return out
    out.files += [
        k
        for k in await session.scalars(select(Resume.file_key).where(Resume.profile_id.in_(pids)))
        if k
    ]
    out.folders += [f"resumes/{pid}" for pid in pids]
    out.entity_ids += pids
    for kept in (Preference, Resume, EmployerBlock):
        out.entity_ids += list(
            await session.scalars(select(kept.id).where(kept.profile_id.in_(pids)))
        )
    for model in (
        ProfileExperience,
        ProfileEducation,
        ProfileSkill,
        Preference,
        Resume,
        EmployerBlock,
    ):
        await session.execute(delete(model).where(model.profile_id.in_(pids)))
    await session.execute(delete(Profile).where(Profile.id.in_(pids)))
    return out
