"""Core background tasks. ``ping`` is the worked example other modules copy."""

from __future__ import annotations

from procrastinate import JobContext, RetryStrategy
from sqlalchemy import select

from app.core.audit_models import AuditLog
from app.core.db import session_scope
from app.core.queue import queue_app

PING_ACTION = "queue.ping"


@queue_app.task(
    name="core.ping",
    queue="default",
    pass_context=True,
    retry=RetryStrategy(max_attempts=3, wait=0),
)
async def ping(context: JobContext, key: str, fail_first: int = 0) -> None:
    """Write one audit row for ``key``. Shows the three rules every task follows.

    * Arguments are JSON values.
    * It is idempotent: running it again for the same ``key`` writes nothing.
    * It may fail and be retried: ``fail_first`` makes the first N attempts
      raise, which the tests use to prove the retry path.
    """
    attempts = context.job.attempts if context.job is not None else 0
    if attempts < fail_first:
        raise RuntimeError(f"ping {key}: planned failure on attempt {attempts + 1}")

    async with session_scope() as session:
        existing = await session.scalar(
            select(AuditLog.id).where(AuditLog.action == PING_ACTION, AuditLog.entity_key == key)
        )
        if existing is not None:
            return
        session.add(
            AuditLog(
                action=PING_ACTION,
                entity_type="queue",
                entity_key=key,
                after={"attempts": attempts + 1},
            )
        )
