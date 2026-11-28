"""Ingestion: upsert, close after two missed runs, reopen, dedupe, skip unchanged work."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import JobSearchFilters
from app.jobs import service
from app.jobs.connectors import BoardNotFoundError
from app.jobs.embedding import PURPOSE as EMBED_PURPOSE
from app.jobs.enrich import PURPOSE as ENRICH_PURPOSE
from app.jobs.ingest import FAILED_VERSION, RefreshOptions, refresh_all, refresh_source
from app.jobs.models import IngestRun, Job, JobSource
from tests.jobs.helpers import MockConnector, calls, make_source, posting, use_fake_enrichment

T0 = datetime(2026, 11, 1, tzinfo=UTC)


def at(day: int) -> RefreshOptions:
    return RefreshOptions(now=T0 + timedelta(days=day))


async def _jobs(db: AsyncSession) -> dict[str, Job]:
    db.expunge_all()
    return {j.external_id or "": j for j in (await db.scalars(select(Job))).all()}


async def test_first_run_stores_enriches_and_embeds(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    board = MockConnector([posting("1"), posting("2", "Data Analyst"), posting("3", "Designer")])
    result = await refresh_source(source.id, options=at(0), connector=board)
    assert (result.fetched, result.new, result.enriched, result.embedded) == (3, 3, 3, 3)
    jobs = await _jobs(db)
    assert set(jobs) == {"1", "2", "3"}
    job = jobs["1"]
    assert (
        job.seniority == "senior"
        and job.work_mode == "remote"
        and job.skills == ["Python", "Postgres"]
    )
    assert job.enriched_hash == job.content_hash
    assert job.embedding is not None and job.embedding_model == "fake/token-hash"
    assert job.embedding_hash and job.embedding_dim == 768
    assert job.source_facts["locations"] == ["Berlin, Germany"]
    run = (await db.scalars(select(IngestRun))).one()
    assert (run.fetched, run.upserted, run.closed, run.error) == (3, 3, 0, None)
    assert run.finished_at is not None


async def test_second_run_makes_no_enrichment_or_embedding_calls(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    board = MockConnector([posting("1"), posting("2", "Data Analyst")])
    await refresh_source(source.id, options=at(0), connector=board)
    assert await calls(db, ENRICH_PURPOSE) == 2
    assert await calls(db, EMBED_PURPOSE) == 1  # one batch
    again = await refresh_source(source.id, options=at(1), connector=board)
    assert (again.new, again.changed, again.enriched, again.embedded) == (0, 0, 0, 0)
    assert await calls(db, ENRICH_PURPOSE) == 2
    assert await calls(db, EMBED_PURPOSE) == 1
    assert (await _jobs(db))["1"].last_seen == T0 + timedelta(days=1)


async def test_changed_posting_is_enriched_and_embedded_again(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    await refresh_source(source.id, options=at(0), connector=MockConnector([posting("1")]))
    old = (await _jobs(db))["1"]
    old_hash, old_vector_hash = old.content_hash, old.embedding_hash
    use_fake_enrichment(skills=["Rust"])
    changed = posting("1", description="Now we build in Rust. Remote within Germany.")
    result = await refresh_source(source.id, options=at(1), connector=MockConnector([changed]))
    assert (result.changed, result.enriched, result.embedded) == (1, 1, 1)
    job = (await _jobs(db))["1"]
    assert job.content_hash != old_hash and job.embedding_hash != old_vector_hash
    assert job.skills == ["Rust"]
    assert await calls(db, ENRICH_PURPOSE) == 2


async def test_missing_twice_closes_and_return_reopens(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    both = MockConnector([posting("1"), posting("2", "Data Analyst")])
    only_one = MockConnector([posting("1")])

    await refresh_source(source.id, options=at(0), connector=both)
    first_miss = await refresh_source(source.id, options=at(1), connector=only_one)
    jobs = await _jobs(db)
    assert jobs["2"].missed_runs == 1 and jobs["2"].closed_at is None
    assert first_miss.closed == 0

    second_miss = await refresh_source(source.id, options=at(2), connector=only_one)
    jobs = await _jobs(db)
    assert second_miss.closed == 1
    assert jobs["2"].closed_at == T0 + timedelta(days=2)
    assert jobs["1"].closed_at is None and jobs["1"].missed_runs == 0
    assert await service.count(db) == 1
    assert await service.count(db, JobSearchFilters(open_only=False)) == 2
    record = await service.get(db, jobs["2"].id)
    assert not record.is_open

    back = await refresh_source(source.id, options=at(3), connector=both)
    jobs = await _jobs(db)
    assert back.reopened == 1
    assert jobs["2"].closed_at is None and jobs["2"].missed_runs == 0
    assert await service.count(db) == 2
    assert back.enriched == 0  # its text did not change
    runs = (await db.scalars(select(IngestRun).order_by(IngestRun.started_at))).all()
    assert [r.closed for r in runs] == [0, 0, 1, 0]


async def test_a_miss_then_a_return_resets_the_count(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    both = MockConnector([posting("1"), posting("2", "Data Analyst")])
    await refresh_source(source.id, options=at(0), connector=both)
    await refresh_source(source.id, options=at(1), connector=MockConnector([posting("1")]))
    await refresh_source(source.id, options=at(2), connector=both)
    await refresh_source(source.id, options=at(3), connector=MockConnector([posting("1")]))
    assert (await _jobs(db))["2"].closed_at is None


async def test_failing_board_marks_source_and_changes_nothing(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    await refresh_source(source.id, options=at(0), connector=MockConnector([posting("1")]))
    for day in (1, 2, 3):
        result = await refresh_source(
            source.id, options=at(day), connector=MockConnector(fail=httpx.ReadTimeout("slow"))
        )
        assert result.error and "ReadTimeout" in result.error
    db.expunge_all()
    row = await db.get(JobSource, source.id)
    assert row is not None and row.status == "failing" and "ReadTimeout" in (row.last_error or "")
    job = (await _jobs(db))["1"]
    assert job.closed_at is None and job.missed_runs == 0  # a failed fetch is not "missing"
    runs = (await db.scalars(select(IngestRun).where(IngestRun.error.is_not(None)))).all()
    assert len(runs) == 3

    # It recovers on the next good run.
    await refresh_source(source.id, options=at(4), connector=MockConnector([posting("1")]))
    db.expunge_all()
    row = await db.get(JobSource, source.id)
    assert row is not None and row.status == "active" and row.last_error is None


async def test_board_not_found_is_recorded(db: AsyncSession) -> None:
    source = await make_source(db)
    result = await refresh_source(
        source.id, options=at(0), connector=MockConnector(fail=BoardNotFoundError("x"))
    )
    assert result.error == "board not found (404)"


async def test_one_failing_board_does_not_stop_the_run(db: AsyncSession, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    use_fake_enrichment()
    good = await make_source(db, "Good", "good")
    bad = await make_source(db, "Bad", "bad")
    boards = {
        "good": MockConnector([posting("1")]),
        "bad": MockConnector(fail=RuntimeError("boom")),
    }
    monkeypatch.setattr("app.jobs.ingest.connector_for", lambda kind, client=None: _Named(boards))
    results = await refresh_all(options=at(0))
    by_board = {r.board: r for r in results}
    assert by_board["greenhouse:good"].new == 1
    assert by_board["greenhouse:bad"].error is not None
    assert {good.id, bad.id} == {j.source_id for j in [*(await _jobs(db)).values()]} | {bad.id}


class _Named:
    """Routes ``fetch(board)`` to the mock for that board token."""

    def __init__(self, boards: dict[str, MockConnector]) -> None:
        self.boards = boards

    async def fetch(self, board: str):  # type: ignore[no-untyped-def]
        return await self.boards[board].fetch(board)

    async def aclose(self) -> None:
        return None


async def test_same_posting_on_two_boards_is_one_job(db: AsyncSession) -> None:
    use_fake_enrichment()
    gh = await make_source(db, "Acme", "acme", "greenhouse")
    ashby = await make_source(db, "Acme", "acme", "ashby")
    same = posting("gh-1")
    copy = posting("ash-9", source="ashby")
    await refresh_source(gh.id, options=at(0), connector=MockConnector([same]))
    second = await refresh_source(ashby.id, options=at(0), connector=MockConnector([copy]))
    assert second.duplicates == 1
    assert second.enriched == 0  # the copy takes the original's fields
    assert await calls(db, ENRICH_PURPOSE) == 1
    jobs = await _jobs(db)
    assert jobs["ash-9"].duplicate_of == jobs["gh-1"].id
    assert jobs["ash-9"].skills == jobs["gh-1"].skills
    assert await service.count(db) == 1
    hits = await service.search(db, query="payment APIs")
    assert [h.job.external_id for h in hits] == ["gh-1"]

    # The original leaves its board; after two misses the copy takes over.
    for day in (1, 2):
        await refresh_source(gh.id, options=at(day), connector=MockConnector([]))
        await refresh_source(ashby.id, options=at(day), connector=MockConnector([copy]))
    jobs = await _jobs(db)
    assert jobs["gh-1"].closed_at is not None
    assert jobs["ash-9"].duplicate_of is None
    assert await service.count(db) == 1
    hits = await service.search(db, query="payment APIs")
    assert [h.job.external_id for h in hits] == ["ash-9"]


async def test_transient_enrichment_failure_is_retried_next_run(db: AsyncSession) -> None:
    from app.llm import LlmError, gateway

    def down(_messages):  # type: ignore[no-untyped-def]
        raise LlmError("rate limited", retryable=True)

    gateway.fake_llm.on_structured(ENRICH_PURPOSE, down)
    source = await make_source(db)
    board = MockConnector([posting("1")])
    first = await refresh_source(source.id, options=at(0), connector=board)
    assert (first.enriched, first.enrich_failed) == (0, 1)
    assert (await _jobs(db))["1"].enriched_hash is None
    use_fake_enrichment()
    second = await refresh_source(source.id, options=at(1), connector=board)
    assert second.enriched == 1


async def test_permanent_enrichment_failure_waits_for_a_content_change(db: AsyncSession) -> None:
    from app.llm import gateway

    def broken(_messages):  # type: ignore[no-untyped-def]
        return {"not": "valid"}

    gateway.fake_llm.on_structured(ENRICH_PURPOSE, broken)
    source = await make_source(db)
    first = await refresh_source(source.id, options=at(0), connector=MockConnector([posting("1")]))
    assert (first.enriched, first.enrich_failed) == (0, 1)
    job = (await _jobs(db))["1"]
    assert job.enrichment_version == FAILED_VERSION and job.seniority is None
    use_fake_enrichment()
    again = await refresh_source(source.id, options=at(1), connector=MockConnector([posting("1")]))
    assert (again.enriched, again.enrich_failed) == (0, 0)
    changed = posting("1", description="New text. Remote within Germany.")
    third = await refresh_source(source.id, options=at(2), connector=MockConnector([changed]))
    assert third.enriched == 1


async def test_embedding_can_be_left_to_the_backfill(db: AsyncSession) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    options = RefreshOptions(now=T0, embed=False)
    result = await refresh_source(
        source.id, options=options, connector=MockConnector([posting("1")])
    )
    assert result.embedded == 0
    assert (await _jobs(db))["1"].embedding is None


async def test_the_work_mode_rule_runs_after_enrichment(db: AsyncSession) -> None:
    """P2-S8 (C.5): enrichment leaves work_mode unknown; a plain statement fills it, for
    new postings and for changed ones."""
    from app.jobs.work_mode_rule import FACT_KEY

    use_fake_enrichment(work_mode=None, work_mode_evidence=None)
    source = await make_source(db)
    hybrid = posting(
        "1",
        description="Backend Engineer. This is a hybrid role, two days per week from the office.",
    )
    await refresh_source(source.id, options=at(0), connector=MockConnector([hybrid]))
    job = (await _jobs(db))["1"]
    assert job.work_mode == "hybrid"
    assert job.source_facts[FACT_KEY]["value"] == "hybrid"

    changed = posting("1", description="Backend Engineer. This role is fully remote.")
    await refresh_source(source.id, options=at(1), connector=MockConnector([changed]))
    job = (await _jobs(db))["1"]
    assert job.work_mode == "remote" and job.source_facts[FACT_KEY]["value"] == "remote"
