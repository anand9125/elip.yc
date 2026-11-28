"""Small enums local to the `people` module."""

from __future__ import annotations

from enum import StrEnum


class ResumeParseStatus(StrEnum):
    PENDING = "pending"  # uploaded, the parse task is queued
    PARSING = "parsing"  # the task is running
    DONE = "done"  # parsed; the profile was built from it
    FAILED = "failed"  # see ``parse_error``
