"""embed() against the fake provider, and the fake vectors themselves."""

from __future__ import annotations

import math

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.llm import gateway
from app.llm.fake import FakeEmbeddingBackend
from tests.llm.helpers import llm_calls


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_fake_vectors_are_768_dimensional_unit_vectors() -> None:
    for text in ["Senior Python engineer", "x", "", "   ", "日本語のテキスト", "C++ / C#"]:
        vector = llm.fake_embedding(text)
        assert len(vector) == 768
        assert math.isclose(math.sqrt(sum(v * v for v in vector)), 1.0, rel_tol=1e-9)


def test_fake_vectors_are_deterministic_and_text_dependent() -> None:
    assert llm.fake_embedding("backend engineer") == llm.fake_embedding("backend engineer")
    assert llm.fake_embedding("backend engineer") != llm.fake_embedding("sales manager")
    # The kind prefix does not move the vector, so queries and documents share a space.
    assert llm.fake_embedding("Instruct: find jobs\nQuery: backend engineer") == llm.fake_embedding(
        "backend engineer"
    )


def test_fake_vectors_put_similar_texts_closer() -> None:
    query = llm.fake_embedding("python backend engineer postgres")
    near = llm.fake_embedding("Senior Backend Engineer. Python, Postgres, APIs.")
    far = llm.fake_embedding("Enterprise Account Executive. Quota, pipeline, SaaS sales.")
    assert cosine(query, near) > cosine(query, far) + 0.2


async def test_embed_returns_one_vector_per_text_in_order(db: AsyncSession) -> None:
    texts = ["alpha role", "beta role", "alpha role", "gamma role"]
    vectors = await llm.embed(texts, kind="document", lane="bulk", purpose="jobs.embed")
    assert len(vectors) == 4
    assert all(len(v) == 768 for v in vectors)
    assert vectors[0] == vectors[2] == llm.fake_embedding("alpha role")
    assert vectors[1] == llm.fake_embedding("beta role")

    rows = await llm_calls(db)
    assert len(rows) == 1
    row = rows[0]
    assert (row.kind, row.purpose, row.provider, row.status) == (
        "embed",
        "jobs.embed",
        "fake",
        "ok",
    )
    assert row.model == llm.FAKE_EMBEDDING_MODEL and row.prompt_version == "v2"
    assert row.meta["lane"] == "bulk" and row.meta["kind"] == "document"
    assert row.meta["texts"] == 4 and row.meta["unique_texts"] == 3
    assert row.cost_usd is None  # self-hosted: no per-call price


async def test_embed_sends_the_kind_prefix(db: AsyncSession) -> None:
    backend = FakeEmbeddingBackend()
    gateway.set_embedding_backend(backend)
    await llm.embed(["a job"], kind=llm.EmbedKind.DOCUMENT, lane=llm.EmbedLane.BULK)
    await llm.embed(["a search"], kind="query", lane="interactive")
    assert backend.batches == [
        ["a job"],
        [
            "Instruct: Given a job search query or a candidate profile, retrieve job postings that match it\nQuery: a search"
        ],
    ]


async def test_embed_empty_list_makes_no_call(db: AsyncSession) -> None:
    assert await llm.embed([], kind="query", lane="interactive") == []
    assert await llm_calls(db) == []


async def test_embed_reports_empty_texts_and_keeps_the_rest(db: AsyncSession) -> None:
    with pytest.raises(llm.EmbeddingInputError) as caught:
        await llm.embed(["good one", "", "   ", "good two"], kind="document", lane="bulk")
    error = caught.value
    assert error.indices == [1, 2]
    assert error.vectors[0] == llm.fake_embedding("good one")
    assert error.vectors[1] is None and error.vectors[2] is None
    assert error.vectors[3] == llm.fake_embedding("good two")

    row = (await llm_calls(db))[0]
    assert row.status == "error" and row.meta["bad_inputs"] == 2


async def test_embed_rejects_unknown_kind_or_lane(db: AsyncSession) -> None:
    with pytest.raises(ValueError):
        await llm.embed(["x"], kind="poem", lane="bulk")
    with pytest.raises(ValueError):
        await llm.embed(["x"], kind="query", lane="express")


async def test_embedding_spec_names_what_produced_the_vector(db: AsyncSession) -> None:
    spec = llm.embedding_spec()
    assert (spec.provider, spec.model, spec.version, spec.dim) == (
        "fake",
        llm.FAKE_EMBEDDING_MODEL,
        "v2",
        768,
    )


async def test_embedding_stats_show_both_lanes(db: AsyncSession) -> None:
    gateway.set_embedding_backend(FakeEmbeddingBackend())
    await llm.embed(["a", "b", "a"], kind="document", lane="bulk")
    stats = llm.embedding_stats()
    assert set(stats) == {"interactive", "bulk"}
    assert stats["bulk"]["texts"] == 3 and stats["bulk"]["deduplicated"] == 1
    assert stats["bulk"]["queued_texts"] == 0 and stats["interactive"]["texts"] == 0
