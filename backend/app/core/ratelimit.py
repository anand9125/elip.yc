"""In-memory sliding-window limits for abuse on cheap routes (L3).

For guessing and spam on routes that cost nothing but must not be hammered:
wrong sign-in codes per address, access requests and invitations per person.
They live in this process's memory, so a restart forgets them and several
API processes each keep their own count. That is enough on one machine; a
shared store is listed under "For production" in ``docs/SECURITY.md``.

Paid actions (model calls) are limited by :mod:`app.core.quotas`, which
counts in the database.
"""

from __future__ import annotations

import time
from collections import deque

from app.core.errors import RateLimitedError


class SlidingWindow:
    """At most ``limit`` hits per key in any ``window_seconds``."""

    def __init__(self, name: str, limit: int, window_seconds: float, message: str) -> None:
        self.name = name
        self.limit = limit
        self.window = window_seconds
        self.message = message
        self._hits: dict[str, deque[float]] = {}

    def _live(self, key: str, now: float) -> deque[float]:
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        return hits

    def check(self, key: str | None) -> None:
        """Raise 429 when ``key`` is already at the limit. Does not count a hit."""
        if not key:
            return
        now = time.monotonic()
        hits = self._live(key, now)
        if len(hits) >= self.limit:
            retry = int(hits[0] + self.window - now) + 1
            raise RateLimitedError(
                self.message, code="rate_limited", details={"retry_after_seconds": retry}
            )

    def hit(self, key: str | None) -> None:
        """Count one hit for ``key``, raising 429 first when it is over the limit."""
        self.check(key)
        self.record(key)

    def record(self, key: str | None) -> None:
        """Count one hit for ``key`` without checking (a failure already happened)."""
        if not key:
            return
        now = time.monotonic()
        self._live(key, now).append(now)
        if len(self._hits) > 10_000:  # forget idle keys
            for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - self.window]:
                del self._hits[k]

    def reset(self) -> None:
        self._hits.clear()


# Wrong sign-in codes from one address, across every email (spraying one guess
# at many accounts). The per-email lock is in app.core.auth_codes.
wrong_codes_per_ip = SlidingWindow(
    "wrong_codes_per_ip",
    limit=30,
    window_seconds=15 * 60,
    message="Too many wrong codes from this network. Try again in a few minutes.",
)
# Organization access requests per person (each lands in the admin queue).
access_requests_per_user = SlidingWindow(
    "access_requests_per_user",
    limit=5,
    window_seconds=24 * 3600,
    message="You have asked for company access too often today. Try again tomorrow.",
)
# Invitation emails per organization (each one emails an address the owner typed).
invitations_per_org = SlidingWindow(
    "invitations_per_org",
    limit=50,
    window_seconds=24 * 3600,
    message="Your organization has sent too many invitations today. Try again tomorrow.",
)

# Job searches per person: a query is embedded, which is a paid call.
job_search_per_user = SlidingWindow(
    "job_search_per_user",
    limit=60,
    window_seconds=60,
    message="Too many searches. Wait a minute and try again.",
)

ALL = (wrong_codes_per_ip, access_requests_per_user, invitations_per_org, job_search_per_user)


def reset_all() -> None:
    for window in ALL:
        window.reset()
