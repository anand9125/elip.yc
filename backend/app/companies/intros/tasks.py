"""The periodic expiry of introduction requests."""

from __future__ import annotations

from datetime import UTC, datetime

from app.companies.intros import service
from app.companies.intros.config import get_intro_settings
from app.core.db import session_scope
from app.core.queue import queue_app


async def run_expiry(now: datetime | None = None) -> dict[str, int]:
    async with session_scope() as session:
        return await service.expire_and_sweep(session, now or datetime.now(UTC))


@queue_app.periodic(cron=get_intro_settings().expire_cron, periodic_id="companies.intro_expiry")
@queue_app.task(
    name="companies.intro_expiry", queue="default", queueing_lock="companies.intro_expiry"
)
async def intro_expiry(timestamp: int) -> dict[str, int]:
    """Expire requests with no reply and withdraw those the person hid. Idempotent."""
    return await run_expiry(datetime.fromtimestamp(timestamp, UTC))
