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
DIGEST_TICK_ID = "delivery.digest_tick"


class _RefreshFlag(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILES, extra="ignore")
    jobs_refresh_enabled: bool | None = None
    digest_tick_enabled: bool | None = None


def _on_outside_development(flag: bool | None, settings: Settings) -> bool:
    if flag is not None:
        return flag
    return settings.app_env != "development"


def job_refresh_enabled(settings: Settings) -> bool:
    """The scheduled job refresh is off in every environment unless
    JOBS_REFRESH_ENABLED=true. It fetches every job board and enriches each new or
    changed posting with a paid model call, so it never starts by itself, in
    production either. One run by hand is still possible with the jobs command."""
    del settings  # the same rule everywhere
    return bool(_RefreshFlag().jobs_refresh_enabled)


def digest_tick_enabled(settings: Settings) -> bool:
    """The morning-digest tick (each due digest runs a paid search) follows the same rule
    (L6): off in development unless DIGEST_TICK_ENABLED=true. One digest by hand
    (`python -m app.delivery.digest run <email>`) does not use the tick."""
    return _on_outside_development(_RefreshFlag().digest_tick_enabled, settings)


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
    else:
        # L1/L6: in development the paid periodic jobs are off unless asked for: the
        # six-hourly board refresh (enrichment) and the digest tick (a search per digest).
        off = set()
        if not job_refresh_enabled(settings):
            off.add(JOB_REFRESH_ID)
            logger.info("jobs.refresh is off (set JOBS_REFRESH_ENABLED=true to schedule it)")
        if not digest_tick_enabled(settings):
            off.add(DIGEST_TICK_ID)
            logger.info("delivery.digest_tick is off in development (set DIGEST_TICK_ENABLED=true)")
        if off:
            local = PeriodicRegistry()  # type: ignore[no-untyped-call]
            local.periodic_tasks = {
                k: v for k, v in registry.periodic_tasks.items() if k[1] not in off
            }
            queue_app.periodic_registry = local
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
