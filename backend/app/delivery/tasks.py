"""Background tasks for the `delivery` module.

Declare tasks on `app.core.queue.queue_app`; see `app/core/tasks.py` for
the pattern. Every task must be idempotent.
"""

from __future__ import annotations

from app.delivery.digest import tasks as digest_tasks  # noqa: F401  (registers the digest tasks)
from app.delivery.tailoring import tasks as tailoring_tasks  # noqa: F401  (P2-S3)
