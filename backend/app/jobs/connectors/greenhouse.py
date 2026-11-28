"""Greenhouse job board API: ``boards-api.greenhouse.io/v1/boards/<token>/jobs``."""

from __future__ import annotations

from typing import Any, ClassVar

from app.contracts import JobSourceKind
from app.jobs.cleanup import html_to_text, parse_timestamp, split_locations
from app.jobs.connectors.base import HttpConnector, Pay, RawPosting

BASE = "https://boards-api.greenhouse.io/v1/boards"


def _pay(job: dict[str, Any]) -> Pay | None:
    for item in job.get("pay_input_ranges") or []:
        low, high, currency = (
            item.get("min_cents"),
            item.get("max_cents"),
            item.get("currency_type"),
        )
        if low and high and currency:
            return Pay(int(low) // 100, int(high) // 100, str(currency).upper())
    return None


def _locations(job: dict[str, Any]) -> list[str]:
    names = split_locations((job.get("location") or {}).get("name"))
    for office in job.get("offices") or []:
        name = (office.get("location") or office.get("name") or "").strip()
        if name and name not in names and len(names) < 12:
            names.append(name)
    return names


def parse(token: str, data: dict[str, Any]) -> list[RawPosting]:
    out: list[RawPosting] = []
    for job in data.get("jobs", []):
        departments = ", ".join(d["name"] for d in job.get("departments") or [] if d.get("name"))
        out.append(
            RawPosting(
                source=JobSourceKind.GREENHOUSE,
                board_token=token,
                external_id=str(job["id"]),
                title=str(job.get("title") or "").strip(),
                description=html_to_text(job.get("content")),
                url=job.get("absolute_url"),
                locations=_locations(job),
                department=departments or None,
                pay=_pay(job),
                posted_at=parse_timestamp(job.get("first_published") or job.get("updated_at")),
            )
        )
    return out


class GreenhouseConnector(HttpConnector):
    kind: ClassVar[JobSourceKind] = JobSourceKind.GREENHOUSE

    async def fetch(self, board: str) -> list[RawPosting]:
        data = await self.get_json(
            f"{BASE}/{board}/jobs", {"content": "true", "pay_transparency": "true"}
        )
        return parse(board, data)

    async def exists(self, board: str) -> int | None:
        data = await self.get_json(f"{BASE}/{board}/jobs")
        return len(data.get("jobs", []))
