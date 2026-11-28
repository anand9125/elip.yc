"""jobs.service: hybrid search with every filter in SQL, count, get, get_many."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import JobSearchFilters, content_hash
from app.core.errors import NotFoundError
from app.jobs import service
from app.jobs.models import Company, Job, JobSource
from app.jobs.search import fuse

T0 = datetime(2026, 11, 1, tzinfo=UTC)


async def _company(db: AsyncSession, name: str, **kw: Any) -> Company:
    company = Company(name=name, **kw)
    db.add(company)
    await db.flush()
    source = JobSource(company_id=company.id, kind="greenhouse", board_token=name.lower())
    db.add(source)
    await db.flush()
    company.__dict__["_source"] = source
    return company


async def _job(db: AsyncSession, company: Company, title: str, text: str, **kw: Any) -> Job:
    source = company.__dict__["_source"]
    embed = kw.pop("embed", True)
    job = Job(
        company_id=company.id,
        source_id=source.id,
        external_id=uuid.uuid4().hex,
        title=title,
        description=text,
        summary=text,
        content_hash=content_hash(title, text),
        first_seen=kw.pop("first_seen", T0),
        last_seen=T0,
        **kw,
    )
    if embed:
        spec = llm.embedding_spec()
        [vector] = await llm.embed([f"{title}\n{text}"], kind="document", lane="bulk")
        job.embedding, job.embedding_model, job.embedding_version = vector, spec.model, spec.version
    db.add(job)
    await db.flush()
    return job


@pytest.fixture
async def index(db: AsyncSession) -> dict[str, Job]:
    acme = await _company(db, "Acme", domain="acme.test", size="51-200")
    big = await _company(db, "Bigco", domain="big.test", size="5001+")
    jobs = {
        "backend": await _job(db, acme, "Backend Engineer", "Build payment APIs in Python and Postgres.",
                              work_mode="remote", seniority="senior", role_type="engineering",
                              industry="fintech", country_codes=["DE"], locations=["Berlin, Germany"],
                              salary_min=70000, salary_max=90000, salary_currency="EUR",
                              employment_type="full_time"),
        "designer": await _job(db, acme, "Product Designer", "Design onboarding flows in Figma.",
                               work_mode="hybrid", seniority="mid", role_type="design",
                               industry="fintech", country_codes=["GB"], locations=["London, UK"],
                               first_seen=T0 + timedelta(days=2)),
        "sales": await _job(db, big, "Account Executive", "Sell enterprise software to banks.",
                            work_mode="onsite", seniority="senior", role_type="sales",
                            industry="saas", country_codes=["US"], locations=["New York, NY"],
                            salary_min=120000, salary_max=150000, salary_currency="USD"),
        "unknown": await _job(db, big, "Data Engineer", "Build data pipelines in Python and Spark."),
        "closed": await _job(db, big, "Old Python Engineer", "Python payments.",
                             closed_at=T0, work_mode="remote"),
    }  # fmt: skip
    await db.commit()
    return jobs


async def _ids(db: AsyncSession, **kw: Any) -> set[str]:
    filters = kw.pop("filters", None)
    hits = await service.search(db, filters=filters, **kw)
    names = {j.id: n for n, j in (_INDEX or {}).items()}
    return {names[h.job.id] for h in hits}


_INDEX: dict[str, Job] | None = None


@pytest.fixture(autouse=True)
def _remember(request: pytest.FixtureRequest) -> None:
    global _INDEX
    _INDEX = request.getfixturevalue("index") if "index" in request.fixturenames else None


async def test_filter_only_is_newest_first_and_open_only(
    db: AsyncSession, index: dict[str, Job]
) -> None:
    hits = await service.search(db)
    assert hits[0].job.id == index["designer"].id
    assert index["closed"].id not in {h.job.id for h in hits}
    assert len(hits) == 4
    assert await service.count(db) == 4


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"work_modes": ["remote"]}, {"backend", "unknown"}),
        ({"work_modes": ["remote"], "include_unknown": False}, {"backend"}),
        ({"exclude_work_modes": ["onsite"]}, {"backend", "designer", "unknown"}),
        ({"seniorities": ["senior"], "include_unknown": False}, {"backend", "sales"}),
        ({"exclude_seniorities": ["senior"]}, {"designer", "unknown"}),
        ({"role_types": ["design"], "include_unknown": False}, {"designer"}),
        ({"exclude_role_types": ["sales"]}, {"backend", "designer", "unknown"}),
        ({"industries": ["fintech"], "include_unknown": False}, {"backend", "designer"}),
        ({"exclude_industries": ["fintech"]}, {"sales", "unknown"}),
        ({"employment_types": ["full_time"], "include_unknown": False}, {"backend"}),
        ({"countries": ["DE", "GB"]}, {"backend", "designer", "unknown"}),
        ({"countries": ["DE", "GB"], "include_unknown": False}, {"backend", "designer"}),
        ({"exclude_countries": ["US"]}, {"backend", "designer", "unknown"}),
        ({"cities": ["berlin"], "include_unknown": False}, {"backend"}),
        ({"exclude_cities": ["London"]}, {"backend", "sales", "unknown"}),
        ({"company_sizes": ["51-200"]}, {"backend", "designer"}),
        ({"exclude_company_sizes": ["51-200"]}, {"sales", "unknown"}),
        ({"exclude_company_domains": ["ACME.test"]}, {"sales", "unknown"}),
        ({"salary_min": 80000, "salary_currency": "EUR", "include_unknown": False}, {"backend"}),
        ({"salary_min": 95000, "salary_currency": "EUR", "include_unknown": False}, set()),
        ({"salary_min": 95000, "salary_currency": "EUR"}, {"designer", "sales", "unknown"}),
        ({"salary_max": 100000, "salary_currency": "USD", "include_unknown": False}, set()),
        ({"salary_max": 130000, "salary_currency": "USD", "include_unknown": False}, {"sales"}),
        ({"first_seen_after": T0 + timedelta(days=1)}, {"designer"}),
        (
            {"open_only": False, "work_modes": ["remote"], "include_unknown": False},
            {"backend", "closed"},
        ),
        ({"origin": "hosted"}, set()),
    ],
)
async def test_every_filter(
    db: AsyncSession, index: dict[str, Job], filters: dict[str, Any], expected: set[str]
) -> None:
    f = JobSearchFilters.model_validate(filters)
    assert await _ids(db, filters=f) == expected
    assert await service.count(db, f) == len(expected)


async def test_exclude_ids(db: AsyncSession, index: dict[str, Job]) -> None:
    f = JobSearchFilters(
        exclude_job_ids=[index["backend"].id], exclude_company_ids=[index["sales"].company_id]
    )
    assert await _ids(db, filters=f) == {"designer"}


async def test_text_and_vector_are_fused(db: AsyncSession, index: dict[str, Job]) -> None:
    hits = await service.search(db, query="python payment APIs")
    assert hits[0].job.id == index["backend"].id
    assert hits[0].text_score is not None and hits[0].vector_score is not None
    assert hits[0].score == pytest.approx(2 / 61)
    assert index["closed"].id not in {h.job.id for h in hits}


async def test_filters_apply_before_ranking(db: AsyncSession, index: dict[str, Job]) -> None:
    hits = await service.search(
        db, query="python", filters=JobSearchFilters(exclude_industries=["fintech"])
    )
    assert next(h.job.id for h in hits) == index["unknown"].id
    assert index["backend"].id not in {h.job.id for h in hits}


async def test_vector_only_and_other_models_are_ignored(
    db: AsyncSession, index: dict[str, Job]
) -> None:
    [query] = await llm.embed(["design onboarding figma"], kind="query", lane="interactive")
    hits = await service.search(db, embedding=query, limit=2)
    assert hits[0].job.id == index["designer"].id and hits[0].text_score is None
    # A vector from another model is never compared.
    index["designer"].embedding_model = "other/model"
    await db.commit()
    hits = await service.search(db, embedding=query)
    assert index["designer"].id not in {h.job.id for h in hits}


async def test_limit_offset_and_cap(db: AsyncSession, index: dict[str, Job]) -> None:
    everything = await service.search(db, query="python engineer")
    page = await service.search(db, query="python engineer", limit=1, offset=1)
    assert [h.job.id for h in page] == [everything[1].job.id]
    assert len(await service.search(db, limit=10_000)) == 4


async def test_search_falls_back_to_text_when_embedding_fails(
    db: AsyncSession, index: dict[str, Job], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*args: Any, **kwargs: Any) -> list[list[float]]:
        raise llm.EmbeddingError("down")

    monkeypatch.setattr("app.jobs.service.llm.embed", down)
    hits = await service.search(db, query="payment")
    assert [h.job.id for h in hits] == [index["backend"].id]
    assert hits[0].vector_score is None


async def test_get_and_get_many(db: AsyncSession, index: dict[str, Job]) -> None:
    record = await service.get(db, index["backend"].id)
    assert record.title == "Backend Engineer" and record.company.name == "Acme"
    assert record.source == "greenhouse" and record.salary_currency == "EUR"
    closed = await service.get(db, index["closed"].id)
    assert closed.closed_at is not None
    with pytest.raises(NotFoundError):
        await service.get(db, uuid.uuid4())
    order = [index["sales"].id, uuid.uuid4(), index["backend"].id]
    assert [r.id for r in await service.get_many(db, order)] == [order[0], order[2]]
    assert await service.get_many(db, []) == []


def test_reciprocal_rank_fusion() -> None:
    fused = fuse({"text": [("a", 1.0), ("b", 0.5)], "vector": [("b", 0.9), ("c", 0.1)]})
    assert [i for i, _, _ in fused] == ["b", "a", "c"]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)
    assert fused[0][2] == {"text": 0.5, "vector": 0.9}


async def test_title_and_summary_matches_rank_before_description_only(db: AsyncSession) -> None:
    acme = await _company(db, "Acme")
    in_body = await _job(db, acme, "Analyst", "Reports.", embed=False)
    in_body.description = "You will also mentor a kubernetes team."
    in_title = await _job(db, acme, "Kubernetes Engineer", "Run clusters.", embed=False)
    await db.commit()
    from app.jobs.search import text_leg

    hits = await text_leg(db, "kubernetes", [Job.closed_at.is_(None)], 10)
    assert [i for i, _ in hits] == [in_title.id, in_body.id]
    assert len(await text_leg(db, "kubernetes", [Job.closed_at.is_(None)], 1)) == 1
