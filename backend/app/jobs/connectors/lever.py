"""Lever postings API: ``api.lever.co/v0/postings/<token>?mode=json``."""

from __future__ import annotations

from typing import Any, ClassVar

from app.contracts import JobSourceKind
from app.jobs.cleanup import dedupe_strings, html_to_text, parse_timestamp, split_locations
from app.jobs.connectors.base import HttpConnector, Pay, RawPosting

BASE = "https://api.lever.co/v0/postings"
WORKPLACE = {"remote": "remote", "hybrid": "hybrid", "on-site": "onsite", "onsite": "onsite"}


def _pay(job: dict[str, Any]) -> Pay | None:
    rng = job.get("salaryRange") or {}
    low, high, currency = rng.get("min"), rng.get("max"), rng.get("currency")
    interval = str(rng.get("interval") or "").lower()
    if not (low and high and currency):
        return None
    if "year" in interval or "annual" in interval:
        return Pay(int(low), int(high), str(currency).upper())
    if "month" in interval:
        return Pay(int(low) * 12, int(high) * 12, str(currency).upper(), "month")
    return None  # hourly or unknown: not a yearly salary


def parse(token: str, data: list[dict[str, Any]]) -> list[RawPosting]:
    out: list[RawPosting] = []
    for job in data:
        cats = job.get("categories") or {}
        parts = [job.get("descriptionPlain") or html_to_text(job.get("description"))]
        for block in job.get("lists") or []:
            parts.append(block.get("text", ""))
            parts.append(html_to_text(block.get("content")))
        parts.append(job.get("additionalPlain") or html_to_text(job.get("additional")))
        locations = [str(x) for x in cats.get("allLocations") or []] or split_locations(
            cats.get("location")
        )
        out.append(
            RawPosting(
                source=JobSourceKind.LEVER,
                board_token=token,
                external_id=str(job["id"]),
                title=str(job.get("text") or "").strip(),
                description="\n".join(p.strip() for p in parts if p and p.strip()),
                url=job.get("hostedUrl"),
                locations=dedupe_strings(locations),
                department=cats.get("team") or cats.get("department"),
                workplace=WORKPLACE.get(str(job.get("workplaceType") or "").lower()),
                employment=cats.get("commitment"),
                pay=_pay(job),
                posted_at=parse_timestamp(job.get("createdAt")),
            )
        )
    return out


class LeverConnector(HttpConnector):
    kind: ClassVar[JobSourceKind] = JobSourceKind.LEVER

    async def fetch(self, board: str) -> list[RawPosting]:
        data = await self.get_json(f"{BASE}/{board}", {"mode": "json"})
        if not isinstance(data, list):
            return []
        return parse(board, data)

    async def exists(self, board: str) -> int | None:
        data = await self.get_json(f"{BASE}/{board}", {"mode": "json"})
        return len(data) if isinstance(data, list) else None
