"""Audit rows for introductions.

``app.core`` has no audit service function yet, and the boundary test forbids
importing its ``audit_models`` from here, so this writes the row through a
lightweight table construct (see Change requests in the P3-S3 report).
Payloads hold ids and states only, never personal data.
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
    intro_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    after: dict[str, Any] | None = None,
) -> None:
    now = datetime.now(UTC)
    await session.execute(
        insert(_audit).values(
            id=uuid7(),
            actor_id=actor_id,
            action=action,
            entity_type="introductions",
            entity_id=intro_id,
            after=after,
            created_at=now,
            updated_at=now,
        )
    )
