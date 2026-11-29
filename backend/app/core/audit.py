"""Write ``audit_log`` rows from any module (P3-S8).

Other modules may not import ``app.core.audit_models`` (the boundary test), so
this is the one way to record an action. Payloads hold ids, states and dates,
never personal data; values are made JSON-safe here (dates, uuids, decimals).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import userdata
from app.core.audit_models import AuditLog
from app.core.logging import get_request_id


async def record(
    session: AsyncSession,
    *,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    entity_key: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> None:
    """Add one audit row to the session (flushed with the caller's transaction)."""
    session.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            entity_key=entity_key,
            before=userdata.plain(before) if before else before,
            after=userdata.plain(after) if after else after,
            request_id=request_id or get_request_id(),
        )
    )
    await session.flush()
