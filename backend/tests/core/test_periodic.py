"""D.1 (P2-S8): the worker that `make dev` starts runs the periodic tasks."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.queue import queue_app


def test_the_worker_registers_the_digest_tick_and_the_job_refresh() -> None:
    queue_app.perform_import_paths()  # what the worker does at start
    ids = {key[1] for key in queue_app.periodic_registry.periodic_tasks}
    assert {"delivery.digest_tick", "jobs.refresh"} <= ids


def test_make_dev_starts_the_worker_on_every_queue() -> None:
    script = (Path(__file__).resolve().parents[3] / "scripts" / "dev.sh").read_text()
    assert "python -m app.core.worker" in script
    assert "--queue" not in script  # every queue, so periodic jobs are picked up


async def test_a_worker_in_tests_defers_no_periodic_job(db: object) -> None:
    from sqlalchemy import text

    from app.core.db import session_scope
    from app.core.worker import run_worker

    await run_worker(wait=False)
    async with session_scope() as session:
        n = await session.scalar(text("SELECT count(*) FROM procrastinate_periodic_defers"))
    assert n == 0
    assert queue_app.periodic_registry.periodic_tasks  # restored afterwards


async def test_worker_periodic_false_pauses_periodic_jobs(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """P3-S8: a gate walk runs the worker with WORKER_PERIODIC=false."""
    from app.core import worker
    from app.core.config import get_settings

    queue_app.perform_import_paths()
    settings = get_settings().model_copy(
        update={"app_env": "development", "worker_periodic": False}
    )
    seen: dict[str, int] = {}

    async def fake_run(s: object, *, wait: bool, queues: object) -> None:
        seen["tasks"] = len(queue_app.periodic_registry.periodic_tasks)

    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(worker, "_run", fake_run)
    await worker.run_worker(wait=False)
    assert seen["tasks"] == 0
    assert queue_app.periodic_registry.periodic_tasks  # restored afterwards


def test_worker_periodic_false_pauses_in_a_fresh_process() -> None:
    """L6: in a new interpreter the task modules are not imported yet; pausing must
    still leave no periodic task (the decorators used to fill the empty registry)."""
    import os
    import subprocess
    import sys

    code = "\n".join(
        [
            "import asyncio",
            "from app.core import worker",
            "from app.core.config import get_settings",
            "from app.core.queue import queue_app",
            "s = get_settings().model_copy(update={'app_env': 'development', 'worker_periodic': False})",
            "worker.get_settings = lambda: s",
            "seen = {}",
            "async def fake_run(_s, *, wait, queues):",
            "    queue_app.perform_import_paths()  # what the real worker does on start",
            "    seen['n'] = len(queue_app.periodic_registry.periodic_tasks)",
            "worker._run = fake_run",
            "asyncio.run(worker.run_worker(wait=False))",
            "print('PERIODIC', seen['n'])",
        ]
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env={**os.environ, "APP_ENV": "development"},
        check=True,
        timeout=120,
    )
    assert "PERIODIC 0" in out.stdout, out.stdout + out.stderr


@pytest.mark.parametrize(
    ("env", "flag", "expected"),
    [
        ("development", None, False),
        ("development", "true", True),
        ("production", None, True),
        ("production", "false", False),
    ],
)
def test_digest_tick_is_off_in_development_unless_asked(monkeypatch, env, flag, expected) -> None:  # type: ignore[no-untyped-def]
    """L6: `make dev` with a real key must spend nothing on its own."""
    from app.core.config import Settings
    from app.core.worker import digest_tick_enabled

    if flag is None:
        monkeypatch.delenv("DIGEST_TICK_ENABLED", raising=False)
    else:
        monkeypatch.setenv("DIGEST_TICK_ENABLED", flag)
    assert digest_tick_enabled(Settings(app_env=env)) is expected  # type: ignore[arg-type]


async def test_development_worker_runs_without_the_digest_tick(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """In development, with periodic jobs on, the paid digest tick and refresh are left
    out; the free introduction expiry stays."""
    from app.core import worker
    from app.core.config import get_settings

    monkeypatch.delenv("DIGEST_TICK_ENABLED", raising=False)
    monkeypatch.delenv("JOBS_REFRESH_ENABLED", raising=False)
    queue_app.perform_import_paths()
    settings = get_settings().model_copy(update={"app_env": "development", "worker_periodic": True})
    seen: dict[str, set[str]] = {}

    async def fake_run(s: object, *, wait: bool, queues: object) -> None:
        seen["ids"] = {k[1] for k in queue_app.periodic_registry.periodic_tasks}

    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(worker, "_run", fake_run)
    await worker.run_worker(wait=False)
    assert worker.DIGEST_TICK_ID not in seen["ids"]
    assert worker.JOB_REFRESH_ID not in seen["ids"]
    assert "companies.intro_expiry" in seen["ids"]


@pytest.mark.parametrize(
    ("env", "flag", "expected"),
    [
        ("development", None, False),
        ("production", None, False),
        ("production", "false", False),
        ("production", "true", True),
        ("development", "true", True),
    ],
)
def test_job_refresh_is_off_everywhere_unless_asked(monkeypatch, env, flag, expected) -> None:  # type: ignore[no-untyped-def]
    """The scraper enriches postings with paid calls: it must never start by itself,
    in production either."""
    from app.core.config import Settings
    from app.core.worker import job_refresh_enabled

    if flag is None:
        monkeypatch.delenv("JOBS_REFRESH_ENABLED", raising=False)
    else:
        monkeypatch.setenv("JOBS_REFRESH_ENABLED", flag)
    assert job_refresh_enabled(Settings(app_env=env)) is expected  # type: ignore[arg-type]
