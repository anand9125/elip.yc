"""The TEI client and the lane scheduler, against a mocked TEI server (no network)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.core.config import Settings
from app.llm import gateway
from app.llm.embeddings import Embedder, TeiBackend
from app.llm.errors import EmbeddingQueueFullError, EmbeddingRequestError
from app.llm.fake import fake_embedding
from app.llm.types import EmbedKind, EmbedLane
from tests.llm.helpers import llm_calls

Handler = Callable[[httpx.Request], httpx.Response]


class MockTei:
    """A stand-in TEI server. Records every request; ``script`` decides the replies."""

    def __init__(
        self, script: Callable[[int, list[str]], httpx.Response | None] | None = None
    ) -> None:
        self.requests: list[dict[str, object]] = []
        self.script = script
        self.delays: list[float] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.hold: asyncio.Event | None = None

    async def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/embed"
        body = json.loads(request.content)
        self.requests.append(body)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.hold is not None:
                await self.hold.wait()
            if self.script is not None:
                scripted = self.script(len(self.requests), body["inputs"])
                if scripted is not None:
                    return scripted
            return httpx.Response(
                200, json=[fake_embedding(t, body["dimensions"]) for t in body["inputs"]]
            )
        finally:
            self.in_flight -= 1

    async def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)

    def backend(self, **kwargs: object) -> TeiBackend:
        return TeiBackend(
            "http://tei.test",
            model="Qwen/Qwen3-Embedding-0.6B",
            dim=768,
            transport=httpx.MockTransport(self.handle),
            sleep=self.sleep,
            **kwargs,  # type: ignore[arg-type]
        )

    @property
    def batches(self) -> list[list[str]]:
        return [list(r["inputs"]) for r in self.requests]  # type: ignore[call-overload]


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "embedding_interactive_batch_size": 4,
        "embedding_interactive_window_ms": 1,
        "embedding_bulk_batch_size": 8,
        "embedding_bulk_window_ms": 1,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[call-arg]


def embedder(server: MockTei, **overrides: object) -> Embedder:
    return Embedder(server.backend(), make_settings(**overrides))


# --- the request ---------------------------------------------------------------


async def test_request_shape_and_prefix() -> None:
    server = MockTei()
    outcome = await embedder(server).embed(["Staff engineer"], EmbedKind.DOCUMENT, EmbedLane.BULK)
    assert server.requests == [{"inputs": ["Staff engineer"], "dimensions": 768, "normalize": True}]
    assert outcome.vectors[0] is not None and len(outcome.vectors[0]) == 768

    await embedder(server).embed(["remote python"], EmbedKind.QUERY, EmbedLane.INTERACTIVE)
    assert server.batches[-1] == [
        "Instruct: Given a job search query or a candidate profile, retrieve job postings that match it\nQuery: remote python"
    ]


async def test_api_key_is_sent_when_configured() -> None:
    seen: list[httpx.Headers] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers)
        return httpx.Response(200, json=[fake_embedding("x")])

    backend = TeiBackend("http://tei.test/", model="m", dim=768, api_key="k-123",
                         transport=httpx.MockTransport(handle))  # fmt: skip
    await backend.embed_batch(["x"], max_retries=0)
    assert seen[0]["authorization"] == "Bearer k-123" and seen[0]["x-api-key"] == "k-123"


async def test_long_text_is_cut_to_the_input_limit() -> None:
    server = MockTei()
    await embedder(server, embedding_max_chars=100).embed(
        ["z" * 5000], EmbedKind.DOCUMENT, EmbedLane.BULK
    )
    sent = server.batches[0][0]
    assert len(sent) == 100 and sent == "z" * 100


# --- batching and dedupe -------------------------------------------------------


async def test_texts_are_sent_in_batches_of_the_lane_size() -> None:
    server = MockTei()
    texts = [f"job {n}" for n in range(20)]
    outcome = await embedder(server).embed(texts, EmbedKind.DOCUMENT, EmbedLane.BULK)
    assert [len(batch) for batch in server.batches] == [8, 8, 4]  # bulk batch size is 8
    assert outcome.vectors == [fake_embedding(f"job {n}") for n in range(20)]  # order kept

    server = MockTei()
    await embedder(server).embed(texts[:10], EmbedKind.QUERY, EmbedLane.INTERACTIVE)
    assert [len(batch) for batch in server.batches] == [4, 4, 2]  # interactive batch size is 4


async def test_identical_texts_in_one_call_are_embedded_once() -> None:
    server = MockTei()
    outcome = await embedder(server).embed(
        ["a", "b", "a", "a", "b"], EmbedKind.DOCUMENT, EmbedLane.BULK
    )
    assert server.batches == [["a", "b"]]
    assert outcome.unique_texts == 2
    assert outcome.vectors[0] == outcome.vectors[2] == outcome.vectors[3]
    assert outcome.vectors[1] == outcome.vectors[4]


async def test_concurrent_calls_share_a_batch_and_identical_texts() -> None:
    server = MockTei()
    emb = embedder(server, embedding_bulk_window_ms=20)
    results = await asyncio.gather(
        emb.embed(["a", "b"], EmbedKind.DOCUMENT, EmbedLane.BULK),
        emb.embed(["b", "c"], EmbedKind.DOCUMENT, EmbedLane.BULK),
        emb.embed(["c", "a"], EmbedKind.DOCUMENT, EmbedLane.BULK),
    )
    assert len(server.requests) == 1  # three callers, one HTTP request
    assert sorted(server.batches[0]) == list("abc")
    assert results[0].vectors[1] == results[1].vectors[0]  # "b" is the same vector for both
    assert emb.stats()["bulk"]["deduplicated"] == 3


async def test_the_same_text_as_document_and_query_is_two_inputs() -> None:
    server = MockTei()
    emb = embedder(server)
    await emb.embed(["python"], EmbedKind.DOCUMENT, EmbedLane.BULK)
    await emb.embed(["python"], EmbedKind.QUERY, EmbedLane.BULK)
    assert server.batches == [
        ["python"],
        [
            "Instruct: Given a job search query or a candidate profile, retrieve job postings that match it\nQuery: python"
        ],
    ]


# --- 429 and 5xx ---------------------------------------------------------------


async def test_429_is_retried_with_backoff_and_honours_retry_after() -> None:
    def script(call: int, inputs: list[str]) -> httpx.Response | None:
        if call == 1:
            return httpx.Response(429, headers={"Retry-After": "3"}, text="Model is overloaded")
        if call == 2:
            return httpx.Response(429, text="Model is overloaded")
        return None

    server = MockTei(script)
    outcome = await embedder(server).embed(["a", "b"], EmbedKind.DOCUMENT, EmbedLane.BULK)
    assert len(server.requests) == 3
    assert outcome.vectors == [fake_embedding("a"), fake_embedding("b")]
    assert len(server.delays) == 2
    assert server.delays[0] >= 3.0  # Retry-After is a floor
    assert 0 < server.delays[1] <= 1.0  # then jittered exponential backoff


@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_5xx_is_retried(status: int) -> None:
    server = MockTei(lambda call, inputs: httpx.Response(status) if call == 1 else None)
    outcome = await embedder(server).embed(["a"], EmbedKind.DOCUMENT, EmbedLane.BULK)
    assert len(server.requests) == 2 and outcome.vectors[0] is not None


async def test_timeouts_and_connection_errors_are_retried() -> None:
    calls = 0

    async def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("slow", request=request)
        if calls == 2:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json=[fake_embedding("a")])

    delays: list[float] = []

    async def sleep(seconds: float) -> None:
        delays.append(seconds)

    backend = TeiBackend("http://tei.test", model="m", dim=768,
                         transport=httpx.MockTransport(handle), sleep=sleep)  # fmt: skip
    assert await backend.embed_batch(["a"], max_retries=5) == [fake_embedding("a")]
    assert calls == 3 and len(delays) == 2


async def test_lanes_have_their_own_retry_budget() -> None:
    always_429 = lambda call, inputs: httpx.Response(429)

    bulk = MockTei(always_429)
    with pytest.raises(EmbeddingRequestError) as caught:
        await embedder(bulk).embed(["a"], EmbedKind.DOCUMENT, EmbedLane.BULK)
    assert caught.value.status == 429
    assert len(bulk.requests) == 6  # the first try and 5 retries: bulk can wait

    interactive = MockTei(always_429)
    with pytest.raises(EmbeddingRequestError):
        await embedder(interactive).embed(["a"], EmbedKind.QUERY, EmbedLane.INTERACTIVE)
    assert len(interactive.requests) == 3  # the first try and 2 retries: a user is waiting


async def test_a_failed_batch_fails_only_its_own_texts() -> None:
    def script(call: int, inputs: list[str]) -> httpx.Response | None:
        return httpx.Response(401, text="bad key") if any("job 9" in t for t in inputs) else None

    server = MockTei(script)
    emb = embedder(server)
    with pytest.raises(EmbeddingRequestError) as caught:
        await emb.embed([f"job {n}" for n in range(12)], EmbedKind.DOCUMENT, EmbedLane.BULK)
    assert caught.value.status == 401
    assert len(server.requests) == 2 and server.delays == []  # 401 is not retried
    assert emb.stats()["bulk"]["failed_batches"] == 1


# --- splitting a failed batch --------------------------------------------------


@pytest.mark.parametrize("status", [413, 422])
async def test_a_bad_input_is_isolated_by_halving_the_batch(status: int) -> None:
    def script(call: int, inputs: list[str]) -> httpx.Response | None:
        if any("POISON" in text for text in inputs):
            return httpx.Response(status, json={"error": "Input validation error"})
        return None

    server = MockTei(script)
    emb = embedder(server)
    texts = [f"job {n}" for n in range(8)]
    texts[5] = "POISON"
    outcome = await emb.embed(texts, EmbedKind.DOCUMENT, EmbedLane.BULK)

    assert outcome.bad_indices == [5]
    assert outcome.vectors[5] is None
    assert all(outcome.vectors[n] == fake_embedding(f"job {n}") for n in range(8) if n != 5)
    # Depth first: all 8 fail; 0-3 pass; 4-7 fail; 4-5 fail; 4 passes; 5 is the bad
    # one; 6-7 pass. Seven requests, and every good text is embedded exactly once.
    assert [len(batch) for batch in server.batches] == [8, 4, 4, 2, 1, 1, 2]
    assert server.delays == []  # a refused input is never retried as-is
    stats = emb.stats()["bulk"]
    assert stats["bisections"] == 3 and stats["bad_inputs"] == 1


async def test_gateway_raises_for_the_bad_input_and_keeps_the_rest(db: AsyncSession) -> None:
    server = MockTei(
        lambda call, inputs: httpx.Response(422) if any("POISON" in t for t in inputs) else None
    )
    gateway.set_embedding_backend(server.backend())
    with pytest.raises(llm.EmbeddingInputError) as caught:
        await llm.embed(["fine", "POISON", "also fine"], kind="document", lane="bulk")
    assert caught.value.indices == [1]
    assert caught.value.vectors[0] == fake_embedding("fine")
    assert caught.value.vectors[2] == fake_embedding("also fine")

    row = (await llm_calls(db))[0]
    assert (row.provider, row.model, row.status) == ("tei", "Qwen/Qwen3-Embedding-0.6B", "error")
    assert row.meta["bad_inputs"] == 1


async def test_gateway_records_a_real_backend_call(db: AsyncSession) -> None:
    server = MockTei()
    gateway.set_embedding_backend(server.backend())
    vectors = await llm.embed(
        ["one", "two"], kind="query", lane="interactive", purpose="jobs.search"
    )
    assert vectors == [fake_embedding("one"), fake_embedding("two")]
    row = (await llm_calls(db))[0]
    assert (row.kind, row.purpose, row.provider, row.status) == (
        "embed",
        "jobs.search",
        "tei",
        "ok",
    )
    assert row.input_tokens and row.meta["tokens_estimated"] is True
    assert llm.embedding_spec().model == "Qwen/Qwen3-Embedding-0.6B"


# --- wrong answers from the server ---------------------------------------------


async def test_wrong_vector_count_or_size_is_an_error() -> None:
    short = MockTei(lambda call, inputs: httpx.Response(200, json=[fake_embedding("a")]))
    with pytest.raises(EmbeddingRequestError, match="1 vectors for 2 inputs"):
        await embedder(short).embed(["a", "b"], EmbedKind.DOCUMENT, EmbedLane.BULK)

    wrong_dim = MockTei(lambda call, inputs: httpx.Response(200, json=[[0.1] * 1024]))
    with pytest.raises(EmbeddingRequestError, match="size 1024, expected 768"):
        await embedder(wrong_dim).embed(["a"], EmbedKind.DOCUMENT, EmbedLane.BULK)


# --- the bounded queue ---------------------------------------------------------


async def test_interactive_lane_fails_fast_when_full() -> None:
    server = MockTei()
    server.hold = asyncio.Event()
    emb = embedder(
        server, embedding_interactive_queue_size=3, embedding_interactive_batch_size=2,
        embedding_interactive_concurrency=1, embedding_interactive_window_ms=0,
    )  # fmt: skip
    first = asyncio.create_task(emb.embed(["a", "b"], EmbedKind.QUERY, EmbedLane.INTERACTIVE))
    await asyncio.sleep(0.02)  # the first batch is now in flight and held by the server
    waiting = asyncio.create_task(
        emb.embed(["c", "d", "e"], EmbedKind.QUERY, EmbedLane.INTERACTIVE)
    )
    await asyncio.sleep(0.02)
    assert emb.stats()["interactive"]["queued_texts"] == 3
    assert emb.stats()["interactive"]["oldest_wait_ms"] > 0

    with pytest.raises(EmbeddingQueueFullError):
        await emb.embed(["f"], EmbedKind.QUERY, EmbedLane.INTERACTIVE)
    assert emb.stats()["interactive"]["rejected_full"] == 1

    server.hold.set()
    assert len((await first).vectors) == 2 and len((await waiting).vectors) == 3


async def test_bulk_lane_waits_when_full_instead_of_failing() -> None:
    server = MockTei()
    server.hold = asyncio.Event()
    emb = embedder(server, embedding_bulk_queue_size=4, embedding_bulk_batch_size=2,
                   embedding_bulk_concurrency=1, embedding_bulk_window_ms=0)  # fmt: skip
    task = asyncio.create_task(
        emb.embed([f"job {n}" for n in range(15)], EmbedKind.DOCUMENT, EmbedLane.BULK)
    )
    await asyncio.sleep(0.03)
    assert not task.done()
    assert emb.stats()["bulk"]["queued_texts"] <= 4  # the bound holds while the caller waits

    server.hold.set()
    outcome = await asyncio.wait_for(task, timeout=5)
    assert outcome.vectors == [fake_embedding(f"job {n}") for n in range(15)]
    assert emb.stats()["bulk"]["rejected_full"] == 0


async def test_a_stuck_bulk_lane_does_not_delay_interactive() -> None:
    hold = asyncio.Event()

    async def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not body["inputs"][0].startswith("Instruct:"):
            await hold.wait()  # bulk work is stuck behind a slow server
        return httpx.Response(200, json=[fake_embedding(t) for t in body["inputs"]])

    backend = TeiBackend(
        "http://tei.test", model="m", dim=768, transport=httpx.MockTransport(handle)
    )
    emb = Embedder(backend, make_settings(embedding_bulk_concurrency=1))
    bulk = asyncio.create_task(
        emb.embed([f"job {n}" for n in range(40)], EmbedKind.DOCUMENT, EmbedLane.BULK)
    )
    await asyncio.sleep(0.02)

    outcome = await asyncio.wait_for(
        emb.embed(["a search"], EmbedKind.QUERY, EmbedLane.INTERACTIVE), timeout=2
    )
    assert outcome.vectors[0] == fake_embedding("a search")
    assert not bulk.done()

    hold.set()
    assert len((await bulk).vectors) == 40


async def test_lane_concurrency_is_bounded() -> None:
    server = MockTei()
    server.hold = asyncio.Event()
    emb = embedder(server, embedding_bulk_concurrency=2, embedding_bulk_batch_size=2)
    task = asyncio.create_task(
        emb.embed([f"job {n}" for n in range(12)], EmbedKind.DOCUMENT, EmbedLane.BULK)
    )
    await asyncio.sleep(0.03)
    assert server.in_flight == 2  # six batches wanted, two allowed at once
    server.hold.set()
    await task
    assert server.max_in_flight == 2 and len(server.requests) == 6


async def test_query_task_is_a_parameter() -> None:
    server = MockTei()
    await embedder(server).embed(
        ["staff engineer"], EmbedKind.QUERY, EmbedLane.INTERACTIVE, task="Find people"
    )
    assert server.batches[-1] == ["Instruct: Find people\nQuery: staff engineer"]


async def test_each_lane_sends_its_own_timeout() -> None:
    seen: list[object] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"]["read"])
        body = json.loads(request.content)
        return httpx.Response(200, json=[fake_embedding(t) for t in body["inputs"]])

    backend = TeiBackend(
        "http://tei.test", model="m", dim=768, transport=httpx.MockTransport(handle)
    )
    emb = Embedder(
        backend,
        make_settings(
            embedding_bulk_timeout_seconds=321.0, embedding_interactive_timeout_seconds=7.0
        ),
    )
    await emb.embed(["a"], EmbedKind.DOCUMENT, EmbedLane.BULK)
    await emb.embed(["b"], EmbedKind.QUERY, EmbedLane.INTERACTIVE)
    assert seen == [321.0, 7.0]
