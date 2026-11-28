"""Shared helpers for the jobs tests: a mocked board, fake enrichment, row counts."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import CompanyData, JobSourceKind
from app.jobs.connectors import HttpConnector, RawPosting
from app.jobs.enrich import PURPOSE, EnrichmentResult
from app.jobs.models import Company, JobSource
from app.llm import gateway
from app.llm.models import LlmCall

BOARD_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "jobs" / "boards"


def board_fixture(name: str) -> Any:
    return json.loads((BOARD_FIXTURES / name).read_text())


def posting(external_id: str, title: str = "Backend Engineer", **kw: Any) -> RawPosting:
    defaults: dict[str, Any] = {
        "source": JobSourceKind.GREENHOUSE,
        "board_token": "acme",
        "description": f"{title}. Build payment APIs in Python and Postgres. Remote within Germany.",
        "locations": ["Berlin, Germany"],
        "url": f"https://example.test/jobs/{external_id}",
    }
    defaults.update(kw)
    return RawPosting(external_id=external_id, title=title, **defaults)


class MockConnector(HttpConnector):
    """A board whose postings the test sets; ``fail`` makes it raise."""

    kind: ClassVar[JobSourceKind] = JobSourceKind.GREENHOUSE

    def __init__(self, postings: Sequence[RawPosting] = (), fail: Exception | None = None) -> None:
        self.postings = list(postings)
        self.fail = fail
        self.calls = 0

    async def fetch(self, board: str) -> list[RawPosting]:
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return list(self.postings)

    async def aclose(self) -> None:
        return None


def fake_result(**overrides: Any) -> EnrichmentResult:
    values: dict[str, Any] = {
        "seniority": "senior",
        "employment_type": "full_time",
        "role_type": "engineering",
        "industry": "fintech",
        "work_mode": "remote",
        "work_mode_evidence": "Remote within Germany",
        "locations": ["Berlin, Germany"],
        "country_codes": ["DE"],
        "salary_min": None,
        "salary_max": None,
        "salary_currency": None,
        "salary_period": None,
        "salary_evidence": None,
        "skills": ["Python", "Postgres"],
        "summary": "Build payment APIs.",
    }
    values.update(overrides)
    return EnrichmentResult.model_validate(values)


def use_fake_enrichment(**overrides: Any) -> None:
    gateway.fake_llm.on_structured(PURPOSE, fake_result(**overrides))


async def make_source(
    session: AsyncSession,
    name: str = "Acme",
    token: str = "acme",
    kind: str = "greenhouse",
    **company: Any,
) -> JobSource:
    row = (await session.scalars(select(Company).where(Company.name == name))).first() or Company(
        name=name, **company
    )
    session.add(row)
    await session.flush()
    source = JobSource(company_id=row.id, kind=kind, board_token=token)
    session.add(source)
    await session.commit()
    return source


async def calls(session: AsyncSession, purpose: str) -> int:
    return int(
        await session.scalar(
            select(func.count()).select_from(LlmCall).where(LlmCall.purpose == purpose)
        )
        or 0
    )


COMPANY = CompanyData(name="Acme", domain="acme.test")
