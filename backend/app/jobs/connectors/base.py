"""The connector interface: one class per job-board source.

A connector turns one board into a list of :class:`RawPosting`. Adding a
source is a new file here plus one line in ``connectors/__init__.py``.
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Protocol

import httpx

from app.contracts import JobSourceKind

logger = logging.getLogger(__name__)

USER_AGENT = "elip-yc-jobs/0.1 (+job index; polite crawler; one request per board)"
DEFAULT_TIMEOUT = httpx.Timeout(45.0, connect=10.0)


@dataclass(frozen=True)
class Pay:
    """A yearly pay range the board itself states (not read from the text)."""

    min: int
    max: int
    currency: str
    interval: str = "year"


@dataclass
class RawPosting:
    """One posting as the board gives it, already turned into plain text."""

    source: JobSourceKind
    board_token: str
    external_id: str
    title: str
    description: str
    url: str | None = None
    locations: list[str] = field(default_factory=list)
    department: str | None = None
    # What the board says outright. ``workplace`` is "remote", "hybrid", "onsite" or None.
    workplace: str | None = None
    employment: str | None = None
    pay: Pay | None = None
    posted_at: datetime | None = None

    def facts(self) -> dict[str, Any]:
        """The board-stated facts, as stored in ``jobs.source_facts``."""
        return {
            "department": self.department,
            "workplace": self.workplace,
            "employment": self.employment,
            "pay": None
            if self.pay is None
            else {
                "min": self.pay.min,
                "max": self.pay.max,
                "currency": self.pay.currency,
                "interval": self.pay.interval,
            },
        }


class BoardNotFoundError(Exception):
    """The board token does not exist on this source (HTTP 404)."""


class Connector(Protocol):
    kind: ClassVar[JobSourceKind]

    async def fetch(self, board: str) -> list[RawPosting]: ...

    async def exists(self, board: str) -> int | None:
        """Number of open postings when the board exists, else None."""
        ...


class HttpConnector:
    """Shared HTTP behaviour: timeouts, retries with backoff, a clear user agent."""

    kind: ClassVar[JobSourceKind]
    retries: int = 3

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._own_client = client is None
        self.client = client or make_client()

    async def aclose(self) -> None:
        if self._own_client:
            await self.client.aclose()

    async def fetch(self, board: str) -> list[RawPosting]:
        raise NotImplementedError

    async def exists(self, board: str) -> int | None:
        raise NotImplementedError

    async def get_json(self, url: str, params: dict[str, str] | None = None) -> Any:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                response = await self.client.get(url, params=params)
            except httpx.TransportError as exc:  # timeouts, resets, DNS
                last = exc
            else:
                if response.status_code == 404:
                    raise BoardNotFoundError(url)
                if response.status_code == 429 or response.status_code >= 500:
                    last = httpx.HTTPStatusError(
                        f"HTTP {response.status_code}", request=response.request, response=response
                    )
                    retry_after = response.headers.get("retry-after", "")
                    if retry_after.isdigit() and attempt < self.retries:
                        await asyncio.sleep(min(int(retry_after), 30))
                        continue
                else:
                    response.raise_for_status()
                    return response.json()
            if attempt < self.retries:
                await asyncio.sleep(min(2**attempt, 8) + random.random())
        assert last is not None
        raise last


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=DEFAULT_TIMEOUT,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        follow_redirects=True,
        limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
    )
