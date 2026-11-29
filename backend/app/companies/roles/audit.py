"""``audit_log`` rows for company actions, through ``app.core.audit``."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit as core_audit


async def write(
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    action: str,
    entity_id: uuid.UUID,
    *,
    entity_type: str = "roles",
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    await core_audit.record(
        session,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        before=before,
        after=after,
    )
