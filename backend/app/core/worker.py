"""The queue worker. Run with ``make worker`` (``python -m app.core.worker``)."""

from __future__ import annotations

import asyncio
import logging

from procrastinate.periodic import PeriodicRegistry
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import models as _all_models  # noqa: F401  (every table's mapper, so FKs resolve in tasks)
from app.core import fake_replies
from app.core.config import ENV_FILES, Settings, get_settings
from app.core.db import dispose_engine
from app.core.logging import configure_logging
from app.core.queue import queue_app

logger = logging.getLogger(__name__)


JOB_REFRESH_ID = "jobs.refresh"


class _RefreshFlag(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILES, extra="ignore")
    jobs_refresh_enabled: bool | None = None


def job_refresh_enabled(settings: Settings) -> bool:
    """The scheduled job refresh runs outside development always, in development on request."""
    flag = _RefreshFlag().jobs_refresh_enabled
    if flag is not None:
        return flag
    return settings.app_env != "development"


async def run_worker(*, wait: bool = True, queues: list[str] | None = None) -> None:
    """Run jobs until stopped. With ``wait=False`` it returns when the queue is empty."""
    settings = get_settings()
    fake_replies.install()
    # Import the task modules first: their @periodic decorators register on whatever
    # registry is current at import time, so swapping first would let them land in
    # the "paused" registry and run anyway (L6: the digest tick ran during a gate walk).
    queue_app.perform_import_paths()  # type: ignore[no-untyped-call]
    registry = queue_app.periodic_registry
    if settings.is_test or not settings.worker_periodic:
        # Tests run the worker to drain the queue; a cron slot falling inside a test
        # (jobs.refresh at 00, 06, 12, 18 UTC) must not fetch real boards (P2-S8).
        # WORKER_PERIODIC=false does the same on purpose, e.g. during a gate walk (P3-S8).
        if not settings.is_test:
            logger.info("periodic jobs paused (WORKER_PERIODIC=false)")
        queue_app.periodic_registry = PeriodicRegistry()  # type: ignore[no-untyped-call]
    elif not job_refresh_enabled(settings):
        # L1: in development the six-hourly board refresh (which can start a paid
        # enrichment run) is off unless JOBS_REFRESH_ENABLED=true.
        local = PeriodicRegistry()  # type: ignore[no-untyped-call]
        local.periodic_tasks = {
            k: v for k, v in registry.periodic_tasks.items() if k[1] != JOB_REFRESH_ID
        }
        queue_app.periodic_registry = local
        logger.info("jobs.refresh is off in development (set JOBS_REFRESH_ENABLED=true)")
    try:
        await _run(settings, wait=wait, queues=queues)
    finally:
        queue_app.periodic_registry = registry


async def _run(settings: Settings, *, wait: bool, queues: list[str] | None) -> None:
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
