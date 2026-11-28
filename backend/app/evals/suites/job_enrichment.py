"""Adapter for ``app.jobs.enrich:enrich_posting(posting: JobData) -> JobData``.

The posting is given as ingestion would hold it before enrichment: company,
source ids, URL, title, plain-text description and the posted locations, with
every structured field empty.
"""

from __future__ import annotations

from typing import Any

from app.contracts import JobData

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
    return [JobData.model_validate(case_input)], {}


def to_actual(result: Any) -> dict[str, Any]:
    data = JobData.model_validate(result).model_dump(mode="json")
    return {name: data[name] for name in (*FIELDS, "industry", "summary", "locations")}
