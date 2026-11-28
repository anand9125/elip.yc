"""Dealbreakers and preferences. Rows are never edited (decision B5).

A change closes the old row (``active`` false, ``closed_at`` set) and, when
there is a replacement, points it at the new row through ``superseded_by``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import PreferenceData, PreferenceKind, PreferenceRecord
from app.core.errors import ConflictError, NotFoundError
from app.people.models import Preference


def to_record(row: Preference) -> PreferenceRecord:
    return PreferenceRecord.model_validate(
        {
            "id": row.id,
            "profile_id": row.profile_id,
            "kind": row.kind,
            "dimension": row.dimension,
            "operator": row.operator,
            "value": row.value,
            "weight": row.weight,
            "statement": row.statement,
            "active": row.active,
            "source_message_id": row.source_message_id,
            "superseded_by": row.superseded_by,
            "closed_at": row.closed_at,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
    )


def _row(profile_id: uuid.UUID, data: PreferenceData, source: uuid.UUID | None) -> Preference:
    # A dealbreaker is a hard rule; its weight is always 1.0.
    weight = 1.0 if data.kind is PreferenceKind.DEALBREAKER else data.weight
    return Preference(
        profile_id=profile_id,
        kind=data.kind.value,
        dimension=data.dimension.value,
        operator=data.operator.value,
        value=data.model_dump(mode="json")["value"],
        weight=weight,
        statement=data.statement,
        source_message_id=source,
        active=True,
    )


async def _get(
    session: AsyncSession, profile_id: uuid.UUID, preference_id: uuid.UUID
) -> Preference:
    row = await session.scalar(
        select(Preference)
        .where(Preference.id == preference_id, Preference.profile_id == profile_id)
        .with_for_update()
    )
    if row is None:
        raise NotFoundError("Preference not found.")
    return row


async def create(
    session: AsyncSession,
    profile_id: uuid.UUID,
    data: PreferenceData,
    *,
    source_message_id: uuid.UUID | None = None,
) -> PreferenceRecord:
    row = _row(profile_id, data, source_message_id)
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return to_record(row)


async def close(
    session: AsyncSession, profile_id: uuid.UUID, preference_id: uuid.UUID
) -> PreferenceRecord:
    row = await _get(session, profile_id, preference_id)
    if not row.active:
        raise ConflictError("This preference is already closed.")
    row.active = False
    row.closed_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    return to_record(row)


async def replace(
    session: AsyncSession,
    profile_id: uuid.UUID,
    preference_id: uuid.UUID,
    data: PreferenceData,
    *,
    source_message_id: uuid.UUID | None = None,
) -> PreferenceRecord:
    """Close ``preference_id`` and add ``data`` in its place. Returns the new row."""
    old = await _get(session, profile_id, preference_id)
    if not old.active:
        raise ConflictError("This preference is already closed; it cannot be changed.")
    new = _row(profile_id, data, source_message_id)
    session.add(new)
    await session.flush()
    old.active = False
    old.closed_at = datetime.now(UTC)
    old.superseded_by = new.id
    await session.flush()
    await session.refresh(new)
    return to_record(new)


async def list_for_profile(
    session: AsyncSession,
    profile_id: uuid.UUID,
    *,
    include_closed: bool = False,
    limit: int | None = None,
    offset: int = 0,
) -> list[PreferenceRecord]:
    query = select(Preference).where(Preference.profile_id == profile_id)
    if not include_closed:
        query = query.where(Preference.active.is_(True))
    query = query.order_by(
        case((Preference.kind == PreferenceKind.DEALBREAKER.value, 0), else_=1),
        Preference.created_at,
        Preference.id,
    ).offset(offset)
    if limit is not None:
        query = query.limit(limit)
    return [to_record(row) for row in await session.scalars(query)]
