"""Ashby posting API: ``api.ashbyhq.com/posting-api/job-board/<token>``."""

from __future__ import annotations

from typing import Any, ClassVar

from app.contracts import JobSourceKind
from app.jobs.cleanup import dedupe_strings, html_to_text, parse_timestamp
from app.jobs.connectors.base import HttpConnector, Pay, RawPosting

BASE = "https://api.ashbyhq.com/posting-api/job-board"
WORKPLACE = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite"}


def _pay(job: dict[str, Any]) -> Pay | None:
    for comp in (job.get("compensation") or {}).get("summaryComponents") or []:
        if comp.get("compensationType") != "Salary":
            continue
        low, high, currency = comp.get("minValue"), comp.get("maxValue"), comp.get("currencyCode")
        interval = str(comp.get("interval") or "").upper()
        if low and high and currency and "YEAR" in interval:
            return Pay(int(low), int(high), str(currency).upper())
    return None


def _workplace(job: dict[str, Any]) -> str | None:
    raw = str(job.get("workplaceType") or "").lower()
    if raw in WORKPLACE:
        return WORKPLACE[raw]
    if job.get("isRemote") is True:
        return "remote"
    return None


def parse(token: str, data: dict[str, Any]) -> list[RawPosting]:
    out: list[RawPosting] = []
    for job in data.get("jobs", []):
        if job.get("isListed") is False:
            continue
        locations = [job.get("location")] + [
            s.get("location") for s in job.get("secondaryLocations") or []
        ]
        out.append(
            RawPosting(
                source=JobSourceKind.ASHBY,
                board_token=token,
                external_id=str(job["id"]),
                title=str(job.get("title") or "").strip(),
                description=html_to_text(job.get("descriptionHtml"))
                or (job.get("descriptionPlain") or ""),
                url=job.get("jobUrl"),
                locations=dedupe_strings([str(x) for x in locations if x]),
                department=job.get("department") or job.get("team"),
                workplace=_workplace(job),
                employment=job.get("employmentType"),
                pay=_pay(job),
                posted_at=parse_timestamp(job.get("publishedAt")),
            )
        )
    return out


class AshbyConnector(HttpConnector):
    kind: ClassVar[JobSourceKind] = JobSourceKind.ASHBY

    async def fetch(self, board: str) -> list[RawPosting]:
        data = await self.get_json(f"{BASE}/{board}", {"includeCompensation": "true"})
        return parse(board, data)

    async def exists(self, board: str) -> int | None:
        data = await self.get_json(f"{BASE}/{board}")
        jobs = data.get("jobs") if isinstance(data, dict) else None
        return None if jobs is None else len(jobs)
