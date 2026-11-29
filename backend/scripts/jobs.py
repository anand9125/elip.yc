"""The scheduled jobs: list them, or run one now.

    uv run python -m scripts.jobs list
    uv run python -m scripts.jobs run delivery.digest_tick
    uv run python -m scripts.jobs run jobs.refresh --force   # may start paid enrichment

``make jobs`` and ``make job id=<periodic id>`` call this. ``run`` performs the
task in this process, right away, the same way the worker would at its cron
slot; work it enqueues (one refresh per board, one digest per person) is then
picked up by the worker under ``make dev``.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from croniter import croniter  # type: ignore[import-untyped]

from app import models as _all_models  # noqa: F401
from app.core.config import get_settings
from app.core.db import dispose_engine
from app.core.queue import queue_app
from app.core.worker import (
    DIGEST_TICK_ID,
    JOB_REFRESH_ID,
    digest_tick_enabled,
    job_refresh_enabled,
)

WHAT = {
    "jobs.refresh": "Refresh every job board (fetch, then enrich changed jobs: can cost money)",
    "delivery.digest_tick": "Queue the morning digests that are due",
    "companies.intro_expiry": "Expire introduction requests past their date",
}


@dataclass(frozen=True)
class Scheduled:
    periodic_id: str
    task_name: str
    cron: str
    next_run: datetime
    enabled: bool
    what: str


def scheduled(now: datetime | None = None) -> list[Scheduled]:
    """Every periodic task the worker knows, with its next run time (UTC)."""
    queue_app.perform_import_paths()  # type: ignore[no-untyped-call]
    now = now or datetime.now(UTC)
    settings = get_settings()
    off = {
        pid
        for pid, on in (
            (JOB_REFRESH_ID, job_refresh_enabled(settings)),
            (DIGEST_TICK_ID, digest_tick_enabled(settings)),
        )
        if not on
    }
    out = []
    for (task_name, pid), periodic in sorted(
        queue_app.periodic_registry.periodic_tasks.items(), key=lambda kv: kv[0][1]
    ):
        nxt = croniter(periodic.cron, now).get_next(datetime)
        out.append(
            Scheduled(
                periodic_id=pid,
                task_name=task_name,
                cron=periodic.cron,
                next_run=nxt,
                enabled=pid not in off,
                what=WHAT.get(pid, ""),
            )
        )
    return out


def print_table(rows: list[Scheduled]) -> None:
    print(f"{'job':<24} {'cron (UTC)':<14} {'next run (UTC)':<18} {'state':<5} what")
    for r in rows:
        state = "on" if r.enabled else "OFF"
        when = r.next_run.strftime("%Y-%m-%d %H:%M") if r.enabled else "-"
        print(f"{r.periodic_id:<24} {r.cron:<14} {when:<18} {state:<5} {r.what}")
    off = {r.periodic_id for r in rows if not r.enabled}
    if JOB_REFRESH_ID in off:
        print("\nOFF: jobs.refresh does not run on its own in development. Set")
        print("JOBS_REFRESH_ENABLED=true (in .env or the environment) to turn it on,")
        print("or run it once with: make job id=jobs.refresh force=1")
    if DIGEST_TICK_ID in off:
        print("\nOFF: delivery.digest_tick does not run on its own in development (each")
        print("due digest runs a paid search). Set DIGEST_TICK_ENABLED=true to turn it on,")
        print("or send one person's digest now:")
        print("  cd backend && uv run python -m app.delivery.digest run <email> --no-matching")
    print("\nRun one now: make job id=<job>")


async def run_now(periodic_id: str, *, force: bool = False) -> Any:
    rows = {r.periodic_id: r for r in scheduled()}
    if periodic_id not in rows:
        raise SystemExit(f"No scheduled job {periodic_id!r}. Known: {', '.join(sorted(rows))}")
    if periodic_id == JOB_REFRESH_ID and not force:
        raise SystemExit(
            "jobs.refresh fetches every board and can start a paid enrichment run.\n"
            "Run it anyway with: make job id=jobs.refresh force=1"
        )
    task = next(
        p.task
        for (_, pid), p in queue_app.periodic_registry.periodic_tasks.items()
        if pid == periodic_id
    )
    async with queue_app.open_async():
        try:
            return await task.func(timestamp=int(time.time()))
        finally:
            await dispose_engine()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.jobs", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="every scheduled job and its next run")
    run = sub.add_parser("run", help="run one scheduled job now")
    run.add_argument("periodic_id")
    run.add_argument("--force", action="store_true", help="allow jobs.refresh")
    args = parser.parse_args(argv)
    if args.command == "list":
        print_table(scheduled())
        return 0
    result = asyncio.run(run_now(args.periodic_id, force=args.force))
    print(f"{args.periodic_id}: done, result {result!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
