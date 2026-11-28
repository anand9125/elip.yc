"""D.1 (P2-S8): the worker that `make dev` starts runs the periodic tasks."""

from __future__ import annotations

from pathlib import Path

from app.core.queue import queue_app


def test_the_worker_registers_the_digest_tick_and_the_job_refresh() -> None:
    queue_app.perform_import_paths()  # what the worker does at start
    ids = {key[1] for key in queue_app.periodic_registry.periodic_tasks}
    assert {"delivery.digest_tick", "jobs.refresh"} <= ids


def test_make_dev_starts_the_worker_on_every_queue() -> None:
    script = (Path(__file__).resolve().parents[3] / "scripts" / "dev.sh").read_text()
    assert "python -m app.core.worker" in script
    assert "--queue" not in script  # every queue, so periodic jobs are picked up
