"""``audit_log`` rows for company actions.

Written through a light table construct, not ``app.core.audit_models``: a
module may not import another module's models (the boundary test). See the
change request in the P3-S2 report for a shared ``core`` helper.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Uuid, column, insert, table
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7

_audit = table(
    "audit_log",
    column("id", Uuid),
    column("actor_id", Uuid),
    column("action"),
    column("entity_type"),
    column("entity_id", Uuid),
    column("before", JSONB),
    column("after", JSONB),
)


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
    await session.execute(
        insert(_audit).values(
            id=uuid7(),
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
        )
    )
