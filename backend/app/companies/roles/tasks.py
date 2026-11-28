"""Queue task: build one shortlist. Idempotent: a finished shortlist is left alone,
and the engine skips work that has not changed."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.companies.models import Shortlist, ShortlistStatus
from app.core.db import session_scope
from app.core.queue import DEFAULT_RETRY, queue_app


async def _mark(shortlist_id: uuid.UUID, status: ShortlistStatus, error: str | None = None) -> None:
    async with session_scope() as session:
        row = await session.get(Shortlist, shortlist_id)
        if row is None or row.status == ShortlistStatus.DONE.value:
            return
        row.status = status.value
        row.error = error
        if status is ShortlistStatus.FAILED:
            row.finished_at = datetime.now(UTC)


@queue_app.task(name="companies.build_shortlist", queue="default", retry=DEFAULT_RETRY)
async def build_shortlist_task(shortlist_id: str) -> dict[str, object]:
    from app.companies.roles import service

    sid = uuid.UUID(shortlist_id)
    await _mark(sid, ShortlistStatus.RUNNING)
    try:
        async with session_scope() as session:
            row = await service.build_shortlist(session, sid)
            out: dict[str, object] = {
                "status": row.status if row else "missing",
                "entries": len(row.entries) if row else 0,
            }
    except Exception as exc:
        await _mark(sid, ShortlistStatus.FAILED, f"{type(exc).__name__}: {exc}"[:2000])
        raise
    return out
