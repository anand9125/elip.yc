"""The queue worker. Run with ``make worker`` (``python -m app.core.worker``)."""

from __future__ import annotations

import asyncio
import logging

from app import models as _all_models  # noqa: F401  (every table's mapper, so FKs resolve in tasks)
from app.core import fake_replies
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.logging import configure_logging
from app.core.queue import queue_app

logger = logging.getLogger(__name__)


async def run_worker(*, wait: bool = True, queues: list[str] | None = None) -> None:
    """Run jobs until stopped. With ``wait=False`` it returns when the queue is empty."""
    settings = get_settings()
    fake_replies.install()
    async with queue_app.open_async():
        logger.info(
            "worker started",
            extra={"database": settings.database_name, "concurrency": settings.worker_concurrency},
        )
        if queues is None:
            await queue_app.run_worker_async(
                concurrency=settings.worker_concurrency, wait=wait, delete_jobs="successful"
            )
        else:
            await queue_app.run_worker_async(
                queues=queues,
                concurrency=settings.worker_concurrency,
                wait=wait,
                delete_jobs="successful",
            )
    await dispose_engine()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
