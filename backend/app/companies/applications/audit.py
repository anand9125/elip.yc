"""Audit rows for applications (ids and states only, never personal data).

Written through a table construct: the boundary test forbids importing
``app.core.audit_models`` here (same as P3-S2 and P3-S3).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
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
    column("after", JSONB),
    column("created_at"),
    column("updated_at"),
)


async def record(
    session: AsyncSession,
    action: str,
    application_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    after: dict[str, Any] | None = None,
) -> None:
    now = datetime.now(UTC)
    await session.execute(
        insert(_audit).values(
            id=uuid7(),
            actor_id=actor_id,
            action=action,
            entity_type="role_applications",
            entity_id=application_id,
            after=after,
            created_at=now,
            updated_at=now,
        )
    )
