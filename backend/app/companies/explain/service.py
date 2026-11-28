"""Company explanations: built with the shortlist, cached per (person version, role hash).

``person_version`` is a hash of everything the explanation reads about the
person (the company view and the shareable wants); ``role_hash`` a hash of
the role's fields and description. A stored explanation is used while both
still match; otherwise it is written again, on the next build or read.

Every read goes through ``people.service.get_profile_for_company`` first, so a
person who has hidden their profile or blocked the employer gets nothing.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.companies.explain.build import explain
from app.companies.explain.models import CompanyExplanationRow
from app.companies.explain.schemas import CompanyExplanation
from app.companies.explain.wants import shareable_wants
from app.companies.models import Role
from app.contracts import CompanyProfileView, PreferenceData
from app.core import userdata

logger = logging.getLogger(__name__)


def _sha(data: Any) -> str:
    raw = json.dumps(data, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def role_hash(role: Role) -> str:
    return _sha({"fields": role.structured_role or {}, "description": role.raw_description})


def person_version(view: CompanyProfileView, preferences: Sequence[PreferenceData]) -> str:
    data = view.model_dump(mode="json", exclude={"id"})
    return _sha({"view": data, "wants": [w.text for w in shareable_wants(preferences)]})


async def _row(
    session: AsyncSession, role_id: uuid.UUID, profile_id: uuid.UUID
) -> CompanyExplanationRow | None:
    return await session.scalar(
        select(CompanyExplanationRow).where(
            CompanyExplanationRow.role_id == role_id,
            CompanyExplanationRow.profile_id == profile_id,
        )
    )


async def explanation_for(
    session: AsyncSession,
    role: Role,
    profile_id: uuid.UUID,
    *,
    match_id: uuid.UUID | None = None,
    view: CompanyProfileView | None = None,
    build: bool = True,
) -> CompanyExplanation | None:
    """The current explanation for this person and role, written now when missing or
    stale (``build=False``: only a current stored one). None when the person is not
    visible to the role's organization, or when writing it failed."""
    from app.companies.roles.service import fields_of
    from app.people import service as people_service

    if view is None:
        view = await people_service.get_profile_for_company(
            session, profile_id, role.organization_id
        )
    if view is None:
        return None
    preferences = await people_service.list_active_preferences(session, profile_id)
    p_version, r_hash = person_version(view, preferences), role_hash(role)
    row = await _row(session, role.id, profile_id)
    if row is not None and row.person_version == p_version and row.role_hash == r_hash:
        return CompanyExplanation.model_validate(row.explanation)
    if not build:
        return None
    try:
        out = await explain(fields_of(role), role.raw_description, view, preferences)
    except Exception as exc:
        logger.warning(
            "company explanation failed",
            extra={"role_id": str(role.id), "error": f"{type(exc).__name__}: {exc}"[:300]},
        )
        return None
    if row is None:
        row = CompanyExplanationRow(role_id=role.id, profile_id=profile_id)
        session.add(row)
    row.match_id = match_id or row.match_id
    row.person_version, row.role_hash = p_version, r_hash
    row.prompt_version = out.prompt_version
    row.explanation = out.model_dump(mode="json")
    await session.flush()
    return out


async def build_for_shortlist(
    session: AsyncSession, role_id: uuid.UUID, match_ids: Sequence[uuid.UUID]
) -> int:
    """Write the explanation of every person on a shortlist (the shortlist task calls
    this). Returns how many are current afterwards. Failures are logged, not raised."""
    from app.matching import service as matching_service

    role = await session.get(Role, role_id)
    if role is None:
        return 0
    done = 0
    for match_id in match_ids:
        try:
            match = await matching_service.get_match(session, match_id)
            async with session.begin_nested():
                if await explanation_for(session, role, match.profile_id, match_id=match_id):
                    done += 1
        except Exception as exc:
            logger.warning("explanation skipped", extra={"error": str(exc)[:300]})
    return done


# --- export and delete (B37) --------------------------------------------------------


async def export_for_user(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    """Explanations written about the person, for their export."""
    from app.people import service as people_service

    pids = await people_service.profile_ids_for_user(session, user_id)
    return {
        "company_explanations": await userdata.rows(
            session,
            select(CompanyExplanationRow).where(CompanyExplanationRow.profile_id.in_(pids)),
        )
    }


async def delete_for_user(session: AsyncSession, user_id: uuid.UUID) -> userdata.Deletion:
    from app.people import service as people_service

    out = userdata.Deletion()
    pids = await people_service.profile_ids_for_user(session, user_id)
    if pids:
        ids = select(CompanyExplanationRow.id).where(CompanyExplanationRow.profile_id.in_(pids))
        out.entity_ids += list(await session.scalars(ids))
        await session.execute(
            delete(CompanyExplanationRow).where(CompanyExplanationRow.profile_id.in_(pids))
        )
    return out
