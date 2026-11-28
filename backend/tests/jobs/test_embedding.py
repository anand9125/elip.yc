"""Embedding: only on change, recorded with model and hash; the backfill is resumable."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import embedding
from app.jobs.ingest import RefreshOptions, refresh_source
from app.jobs.models import Job
from app.llm import EmbeddingError, gateway
from app.llm.fake import FakeEmbeddingBackend
from tests.jobs.helpers import MockConnector, calls, make_source, posting, use_fake_enrichment


async def _ingest_without_vectors(db: AsyncSession, n: int) -> None:
    use_fake_enrichment()
    source = await make_source(db)
    board = MockConnector([posting(str(i), f"Engineer {i}") for i in range(n)])
    await refresh_source(source.id, options=RefreshOptions(embed=False), connector=board)


async def _vectors(db: AsyncSession) -> list[Job]:
    db.expunge_all()
    return list((await db.scalars(select(Job).where(Job.embedding.is_not(None)))).all())


async def test_backfill_embeds_everything_missing_in_batches(db: AsyncSession) -> None:
    await _ingest_without_vectors(db, 7)
    assert await embedding.count_missing(db) == 7
    result = await embedding.backfill(db, batch=3)
    assert (result.embedded, result.batches, result.remaining) == (7, 3, 0)
    assert await calls(db, embedding.PURPOSE) == 3
    rows = await _vectors(db)
    assert len(rows) == 7
    assert {r.embedding_model for r in rows} == {"fake/token-hash"}
    assert all(r.embedding_hash and r.embedding_dim == 768 and r.embedding_version for r in rows)
    # Nothing left: a second backfill makes no calls.
    again = await embedding.backfill(db, batch=3)
    assert again.embedded == 0 and await calls(db, embedding.PURPOSE) == 3


async def test_backfill_with_a_limit_resumes_where_it_stopped(db: AsyncSession) -> None:
    await _ingest_without_vectors(db, 5)
    first = await embedding.backfill(db, limit=2, batch=10)
    assert (first.embedded, first.remaining) == (2, 3)
    second = await embedding.backfill(db, batch=10, order="spread")
    assert (second.embedded, second.remaining) == (3, 0)


async def test_a_new_model_needs_new_vectors(db: AsyncSession) -> None:
    await _ingest_without_vectors(db, 2)
    await embedding.backfill(db)

    class OtherModel(FakeEmbeddingBackend):
        name = "fake"
        model = "fake/other"

    gateway.set_embedding_backend(OtherModel())
    assert await embedding.count_missing(db) == 2
    await embedding.backfill(db)
    assert {r.embedding_model for r in await _vectors(db)} == {"fake/other"}


async def test_server_down_stops_cleanly(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _ingest_without_vectors(db, 2)

    async def down(*args: object, **kwargs: object) -> list[list[float]]:
        raise EmbeddingError("server down")

    monkeypatch.setattr("app.jobs.embedding.llm.embed", down)
    result = await embedding.backfill(db)
    assert result.embedded == 0 and result.stopped is not None and result.remaining == 2


async def test_bad_inputs_keep_the_good_vectors(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.llm import EmbeddingInputError

    await _ingest_without_vectors(db, 3)

    async def partial(texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        vectors: list[list[float] | None] = [[0.1] * 768 for _ in texts]
        vectors[1] = None
        raise EmbeddingInputError([1], vectors)

    monkeypatch.setattr("app.jobs.embedding.llm.embed", partial)
    result = await embedding.backfill(db, batch=3)
    assert result.embedded == 2 and result.remaining == 1


async def test_unchanged_text_is_not_embedded_again(db: AsyncSession) -> None:
    await _ingest_without_vectors(db, 2)
    await embedding.backfill(db)
    jobs = list((await db.scalars(select(Job))).all())
    assert await embedding.embed_jobs(db, jobs) == 0


async def test_backfill_scope_india_or_remote(db: AsyncSession) -> None:
    await _ingest_without_vectors(db, 4)
    rows = list((await db.scalars(select(Job).order_by(Job.id))).all())
    rows[0].country_codes, rows[0].work_mode = ["IN"], "onsite"  # in India
    rows[1].country_codes, rows[1].work_mode = [], "remote"  # remote, anywhere
    rows[2].country_codes, rows[2].work_mode = ["US"], "remote"  # remote, US only
    rows[3].country_codes, rows[3].work_mode = ["GB"], "onsite"
    await db.commit()
    assert await embedding.count_missing(db, "india-or-remote") == 2
    result = await embedding.backfill(db, scope="india-or-remote")
    assert (result.embedded, result.remaining) == (2, 0)
    assert await embedding.count_missing(db) == 2  # the rest wait for the full backfill
    with pytest.raises(ValueError):
        await embedding.backfill(db, scope="mars")
