"""Backoff with jitter, shared by the chat and embedding paths."""

from __future__ import annotations

import random


def backoff_seconds(
    attempt: int,
    *,
    base: float = 0.5,
    factor: float = 2.0,
    cap: float = 20.0,
    retry_after: float | None = None,
) -> float:
    """How long to wait before retry number ``attempt`` (1 for the first retry).

    Exponential with "equal jitter": half fixed, half random, so many callers
    hitting the same 429 do not all come back at the same instant. A
    ``Retry-After`` from the server is a floor.
    """
    ceiling = min(cap, base * (factor ** (attempt - 1)))
    delay = ceiling / 2 + random.uniform(0, ceiling / 2)
    if retry_after is not None:
        delay = max(delay, min(retry_after, cap))
    return delay


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None
