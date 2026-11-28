"""Adapter for ``app.jobs.enrich:enrich_posting(posting: RawPosting, company: CompanyData) -> JobData``.

The case input is stored as a ``JobData`` with every structured field empty:
company, source ids, URL, title, plain-text description and the posted
locations. It is turned into what a board connector gives enrichment: a
``RawPosting`` (with no board-stated facts, so the text alone decides) and
the company.
"""

from __future__ import annotations

from typing import Any

from app.contracts import JobData
from app.jobs.connectors.base import RawPosting

FIELDS = (
    "seniority",
    "work_mode",
    "employment_type",
    "role_type",
    "country_codes",
    "salary_min",
    "salary_max",
    "salary_currency",
    "skills",
)


def build_call(case_input: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    data = JobData.model_validate(case_input)
    posting = RawPosting(
        source=data.source,
        board_token=data.board_token or "",
        external_id=data.external_id or "",
        title=data.title,
        description=data.description,
        url=data.url,
        locations=list(data.locations),
    )
    return [posting, data.company], {}


def to_actual(result: Any) -> dict[str, Any]:
    data = JobData.model_validate(result).model_dump(mode="json")
    return {name: data[name] for name in (*FIELDS, "industry", "summary", "locations")}
