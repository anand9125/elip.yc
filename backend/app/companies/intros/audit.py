"""Audit rows for introductions (ids and states only, never personal data)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit as core_audit


async def record(
    session: AsyncSession,
    action: str,
    intro_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    after: dict[str, Any] | None = None,
) -> None:
    await core_audit.record(
        session,
        action=action,
        entity_type="introductions",
        entity_id=intro_id,
        actor_id=actor_id,
        after=after,
    )
