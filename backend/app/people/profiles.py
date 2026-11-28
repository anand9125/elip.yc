"""Profiles: build, replace, read, hash and embed. Internal to `people`.

``content_hash`` covers everything matching reads: every ``ProfileData``
field except contact details. The seed script uses the same definition.
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import delete, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import (
    ContactData,
    EducationData,
    ExperienceData,
    ProfileData,
    ProfileRecord,
    SkillData,
    content_hash,
    profile_embedding_text,
)
from app.core.errors import NotFoundError
from app.llm import EmbedKind, EmbedLane
from app.people.models import Profile, ProfileEducation, ProfileExperience, ProfileSkill

logger = logging.getLogger(__name__)

EMBED_PURPOSE = "people.profile_embedding"


def profile_content_hash(data: ProfileData) -> str:
    return content_hash(data.model_dump_json(exclude={"contact"}))


async def _children(
    session: AsyncSession, profile_id: uuid.UUID
) -> tuple[list[ProfileExperience], list[ProfileEducation], list[ProfileSkill]]:
    exps = list(
        await session.scalars(
            select(ProfileExperience)
            .where(ProfileExperience.profile_id == profile_id)
            .order_by(ProfileExperience.position)
        )
    )
    edus = list(
        await session.scalars(
            select(ProfileEducation)
            .where(ProfileEducation.profile_id == profile_id)
            .order_by(ProfileEducation.position)
        )
    )
    skills = list(
        await session.scalars(
            select(ProfileSkill)
            .where(ProfileSkill.profile_id == profile_id)
            .order_by(ProfileSkill.position)
        )
    )
    return exps, edus, skills


async def load_data(session: AsyncSession, row: Profile) -> ProfileData:
    exps, edus, skills = await _children(session, row.id)
    return ProfileData(
        contact=ContactData(
            full_name=row.full_name,
            email=row.contact_email,
            phone=row.phone,
            links=list(row.links or []),
        ),
        headline=row.headline,
        summary=row.summary,
        years_experience=row.years_experience,
        seniority=row.seniority,
        current_title=row.current_title,
        current_company=row.current_company,
        location=row.location,
        country=row.country,
        work_authorization=row.work_authorization,
        experiences=[ExperienceData.model_validate(e) for e in exps],
        education=[EducationData.model_validate(e) for e in edus],
        skills=[SkillData.model_validate(s) for s in skills],
    )


async def to_record(session: AsyncSession, row: Profile) -> ProfileRecord:
    if inspect(row).expired_attributes:
        await session.refresh(row)  # e.g. updated_at after a flush or commit
    data = await load_data(session, row)
    return ProfileRecord(
        **data.model_dump(),
        id=row.id,
        user_id=row.user_id,
        visibility=row.visibility,
        content_hash=row.content_hash,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def get_row(session: AsyncSession, profile_id: uuid.UUID) -> Profile:
    row = await session.get(Profile, profile_id)
    if row is None:
        raise NotFoundError("Profile not found.")
    return row


async def get_or_create_for_user(session: AsyncSession, user_id: uuid.UUID) -> Profile:
    row = await session.scalar(select(Profile).where(Profile.user_id == user_id))
    if row is None:
        row = Profile(user_id=user_id, content_hash=profile_content_hash(ProfileData()))
        session.add(row)
        await session.flush()
    return row


async def write_data(session: AsyncSession, row: Profile, data: ProfileData) -> bool:
    """Replace the profile's contents with ``data``. Returns True when the
    content hash changed (matching must re-run, the embedding is stale)."""
    row.full_name = data.contact.full_name
    row.contact_email = data.contact.email
    row.phone = data.contact.phone
    row.links = list(data.contact.links)
    row.headline = data.headline
    row.summary = data.summary
    row.years_experience = data.years_experience
    row.seniority = data.seniority.value if data.seniority else None
    row.current_title = data.current_title
    row.current_company = data.current_company
    row.location = data.location
    row.country = data.country
    row.work_authorization = data.work_authorization

    for model in (ProfileExperience, ProfileEducation, ProfileSkill):
        await session.execute(delete(model).where(model.profile_id == row.id))
    for position, exp in enumerate(data.experiences):
        session.add(ProfileExperience(profile_id=row.id, position=position, **exp.model_dump()))
    for position, edu in enumerate(data.education):
        session.add(ProfileEducation(profile_id=row.id, position=position, **edu.model_dump()))
    seen: set[str] = set()
    for skill in data.skills:
        key = skill.name.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        session.add(
            ProfileSkill(
                profile_id=row.id,
                position=len(seen) - 1,
                name=skill.name.strip(),
                normalized_name=key,
                years=skill.years,
            )
        )

    digest = profile_content_hash(data)
    changed = digest != row.content_hash
    row.content_hash = digest
    await session.flush()
    return changed


async def embed_profile(session: AsyncSession, row: Profile, *, force: bool = False) -> bool:
    """Embed the profile on the interactive lane when its embedded text or the
    embedding model changed. Returns True when a new vector was written."""
    data = await load_data(session, row)
    text = profile_embedding_text(data)
    if not text.strip() or (not data.experiences and not data.skills and not data.summary):
        return False  # nothing worth embedding yet
    spec = llm.embedding_spec()
    digest = content_hash(text)
    if (
        not force
        and row.embedding is not None
        and row.embedding_hash == digest
        and row.embedding_model == spec.model
        and row.embedding_version == spec.version
    ):
        return False
    [vector] = await llm.embed(
        [text], EmbedKind.DOCUMENT, EmbedLane.INTERACTIVE, purpose=EMBED_PURPOSE
    )
    row.embedding = vector
    row.embedding_model = spec.model
    row.embedding_version = spec.version
    row.embedding_dim = spec.dim
    row.embedding_hash = digest
    await session.flush()
    logger.info("profile embedded", extra={"profile_id": str(row.id), "model": spec.model})
    return True
