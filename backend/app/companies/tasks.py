"""Background tasks for the `companies` module.

Declare tasks on `app.core.queue.queue_app`; see `app/core/tasks.py` for
the pattern. Every task must be idempotent.
"""

from __future__ import annotations

from app.companies.intros import tasks as _intros_tasks  # noqa: F401  (P3-S3)
from app.companies.roles import tasks as roles_tasks  # noqa: F401  (P3-S2)
