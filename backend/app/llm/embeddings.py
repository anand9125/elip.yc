"""The embedding client and its two lanes.

A Python port of the ideas in Libra's ``gpuClient.ts`` and
``embeddingRouter.ts``: one HTTP client for a TEI server, and in front of it a
small scheduler per lane that batches requests, shares the work for identical
texts, admits work with a bound, and isolates a bad input by splitting a
failed batch in half.

* ``interactive``: a user is waiting. Small batches, a short batching window,
  few retries, and when its queue is full it fails at once
  (``EmbeddingQueueFullError``) instead of making the user wait.
* ``bulk``: ingestion and backfills. Large batches, many retries with backoff
  on 429, and when its queue is full the caller waits (backpressure).

Each lane has its own queue and its own concurrency, so a bulk burst never
takes an interactive slot (decision B11).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.llm.errors import (
    EmbeddingError,
    EmbeddingInputError,
    EmbeddingQueueFullError,
    EmbeddingRequestError,
)
from app.llm.retry import backoff_seconds, parse_retry_after
from app.llm.types import JOB_SEARCH_TASK, EmbedKind, EmbedLane

logger = logging.getLogger(__name__)


def query_prefix(task: str | None = None) -> str:
    """Qwen3's own query format (decision B27): ``Instruct: <task>\nQuery: ``."""
    return f"Instruct: {task or JOB_SEARCH_TASK}\nQuery: "


RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
# The server refused the content of the batch: retrying the same batch cannot
# help, splitting it can.
BISECT_STATUS = frozenset({400, 413, 422})

Sleep = Callable[[float], Awaitable[None]]


class EmbeddingBackend(Protocol):
    name: str
    model: str

    async def embed_batch(
        self, inputs: list[str], *, max_retries: int, timeout: float | None = None
    ) -> list[list[float]]:
        """Vectors for ``inputs`` (already prefixed), in order. ``timeout`` is per request."""
        ...

    async def aclose(self) -> None: ...


def prepare_input(text: str, kind: EmbedKind, max_chars: int, task: str | None = None) -> str:
    """Add the query instruction (documents get none) and cut to the input limit.

    About three characters per token for this model on mixed-language text, so
    12,000 characters stays under TEI's 4,096-token limit with room to spare.
    """
    prefix = query_prefix(task) if kind == EmbedKind.QUERY else ""
    return (prefix + text)[:max_chars]


class TeiBackend:
    """Hugging Face Text Embeddings Inference over HTTP (``POST /embed``)."""

    name = "tei"

    def __init__(
        self,
        base_url: str,
        *,
        model: str,
        dim: int,
        api_key: str | None = None,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.model = model
        self.dim = dim
        self._sleep = sleep
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
            headers["X-API-Key"] = api_key
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
            headers=headers,
            transport=transport,
        )
        self.retries = 0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def embed_batch(
        self, inputs: list[str], *, max_retries: int, timeout: float | None = None
    ) -> list[list[float]]:
        attempt = 0
        request_timeout = (
            httpx.Timeout(timeout, connect=min(timeout, 10.0))
            if timeout
            else httpx.USE_CLIENT_DEFAULT
        )
        while True:
            attempt += 1
            status: int | None = None
            retry_after: float | None = None
            try:
                # The model is 1024-dimensional; the server cuts to `dim` (Matryoshka).
                response = await self._http.post(
                    "/embed",
                    json={"inputs": inputs, "dimensions": self.dim, "normalize": True},
                    timeout=request_timeout,
                )
                status = response.status_code
                if status == 200:
                    return self._parse(response, len(inputs))
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                message = f"embedding server answered {status}: {response.text[:300]}"
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                message = f"embedding server unreachable: {type(exc).__name__}: {exc}"

            retryable = status is None or status in RETRYABLE_STATUS
            if not retryable or attempt > max_retries:
                raise EmbeddingRequestError(message, status=status, attempts=attempt)
            delay = backoff_seconds(attempt, retry_after=retry_after)
            self.retries += 1
            logger.warning(
                "embedding request failed; retrying",
                extra={
                    "status": status,
                    "attempt": attempt,
                    "delay_s": round(delay, 2),
                    "texts": len(inputs),
                },
            )
            await self._sleep(delay)

    def _parse(self, response: httpx.Response, expected: int) -> list[list[float]]:
        data: Any = response.json()
        if not isinstance(data, list) or len(data) != expected:
            got = len(data) if isinstance(data, list) else type(data).__name__
            raise EmbeddingRequestError(
                f"embedding server returned {got} vectors for {expected} inputs", status=200
            )
        for vector in data:
            if not isinstance(vector, list) or len(vector) != self.dim:
                size = len(vector) if isinstance(vector, list) else type(vector).__name__
                raise EmbeddingRequestError(
                    f"embedding server returned a vector of size {size}, expected {self.dim}",
                    status=200,
                )
        return data


class OpenAIEmbeddingBackend:
    """OpenAI's embeddings endpoint (decision A17): ``text-embedding-3-small`` at
    ``dim`` dimensions. No prefix and no instruction on any text (B30).

    ``last_tokens`` is the usage OpenAI reported for the batch just returned;
    the scheduler reads it straight after the await, so concurrent batches
    cannot mix it up.
    """

    name = "openai"

    def __init__(
        self,
        api_key: str | None,
        *,
        model: str,
        dim: int,
        base_url: str | None = None,
        timeout: float = 60.0,
        sleep: Sleep = asyncio.sleep,
        client: Any = None,
    ) -> None:
        self.api_model = model
        self.model = f"openai/{model}"
        self.dim = dim
        self._sleep = sleep
        self.last_tokens: int | None = None
        if client is None:
            from openai import AsyncOpenAI

            if not api_key:
                from app.llm.errors import LlmConfigError

                raise LlmConfigError(
                    "OPENAI_API_KEY is not set; it is needed for EMBEDDING_PROVIDER=openai."
                )
            client = AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)
        self._client = client

    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            await close()

    async def embed_batch(
        self, inputs: list[str], *, max_retries: int, timeout: float | None = None
    ) -> list[list[float]]:
        import openai

        attempt = 0
        while True:
            attempt += 1
            status: int | None = None
            try:
                response = await self._client.embeddings.create(
                    model=self.api_model,
                    input=inputs,
                    dimensions=self.dim,
                    encoding_format="float",
                    **({"timeout": timeout} if timeout else {}),
                )
                vectors = [item.embedding for item in sorted(response.data, key=lambda d: d.index)]
                if len(vectors) != len(inputs) or any(len(v) != self.dim for v in vectors):
                    raise EmbeddingRequestError(
                        "OpenAI returned the wrong number or size of vectors", status=200
                    )
                usage = getattr(response, "usage", None)
                self.last_tokens = int(usage.prompt_tokens) if usage is not None else None
                return vectors
            except openai.APIStatusError as exc:
                status = exc.status_code
                message = f"OpenAI embeddings answered {status}: {str(exc)[:300]}"
            except (openai.APIConnectionError, openai.APITimeoutError) as exc:
                message = f"OpenAI embeddings unreachable: {type(exc).__name__}: {exc}"
            retryable = status is None or status in RETRYABLE_STATUS
            if not retryable or attempt > max_retries:
                raise EmbeddingRequestError(message, status=status, attempts=attempt)
            await self._sleep(backoff_seconds(attempt))


# --- the lane scheduler -------------------------------------------------------


@dataclass(frozen=True)
class LaneConfig:
    lane: EmbedLane
    max_batch_size: int
    window_ms: int
    max_concurrent: int
    max_queue: int
    max_retries: int
    wait_when_full: bool
    timeout_seconds: float | None = None


def lane_configs(settings: Settings, backend: str = "tei") -> dict[EmbedLane, LaneConfig]:
    """``backend="openai"`` uses the OpenAI bulk batch size (a CPU TEI needs small batches)."""
    bulk_batch = (
        settings.embedding_openai_batch_size
        if backend == "openai"
        else settings.embedding_bulk_batch_size
    )
    return {
        EmbedLane.INTERACTIVE: LaneConfig(
            lane=EmbedLane.INTERACTIVE,
            max_batch_size=settings.embedding_interactive_batch_size,
            window_ms=settings.embedding_interactive_window_ms,
            max_concurrent=settings.embedding_interactive_concurrency,
            max_queue=settings.embedding_interactive_queue_size,
            max_retries=settings.embedding_interactive_max_retries,
            wait_when_full=False,
            timeout_seconds=settings.embedding_interactive_timeout_seconds,
        ),
        EmbedLane.BULK: LaneConfig(
            lane=EmbedLane.BULK,
            max_batch_size=bulk_batch,
            window_ms=settings.embedding_bulk_window_ms,
            max_concurrent=settings.embedding_bulk_concurrency,
            max_queue=settings.embedding_bulk_queue_size,
            max_retries=settings.embedding_bulk_max_retries,
            wait_when_full=True,
            timeout_seconds=settings.embedding_bulk_timeout_seconds,
        ),
    }


@dataclass
class _Item:
    key: str
    text: str
    future: asyncio.Future[list[float]]
    enqueued_at: float


@dataclass
class LaneStats:
    """Pressure and totals for one lane. Read through ``embedding_stats()``."""

    lane: str
    queued_texts: int = 0
    queued_chars: int = 0
    oldest_wait_ms: float = 0.0
    in_flight_batches: int = 0
    requests: int = 0
    texts: int = 0
    deduplicated: int = 0
    batches: int = 0
    bisections: int = 0
    bad_inputs: int = 0
    failed_batches: int = 0
    rejected_full: int = 0

    def as_dict(self) -> dict[str, int | float | str]:
        return dict(self.__dict__)


@dataclass
class LaneScheduler:
    """Batches, deduplicates and bounds the work of one lane."""

    config: LaneConfig
    backend: EmbeddingBackend
    stats: LaneStats = field(init=False)
    _queue: deque[_Item] = field(init=False, default_factory=deque)
    _pending: dict[str, asyncio.Future[list[float]]] = field(init=False, default_factory=dict)
    # Reported tokens per input text (a batch's usage shared by length), read once.
    _tokens: dict[str, float] = field(init=False, default_factory=dict)
    _drain_task: asyncio.Task[None] | None = field(init=False, default=None)
    _batch_tasks: set[asyncio.Task[None]] = field(init=False, default_factory=set)
    _slots: asyncio.Semaphore = field(init=False)
    _space: asyncio.Condition = field(init=False)

    def __post_init__(self) -> None:
        self.stats = LaneStats(lane=self.config.lane.value)
        self._slots = asyncio.Semaphore(self.config.max_concurrent)
        self._space = asyncio.Condition()

    def snapshot(self) -> LaneStats:
        self.stats.queued_texts = len(self._queue)
        self.stats.queued_chars = sum(len(item.text) for item in self._queue)
        self.stats.oldest_wait_ms = (
            (time.monotonic() - self._queue[0].enqueued_at) * 1000 if self._queue else 0.0
        )
        self.stats.in_flight_batches = len(self._batch_tasks)
        return self.stats

    async def submit(self, inputs: list[str]) -> list[list[float] | BaseException]:
        """Vectors (or the error) for each input, in order.

        Identical inputs, in this call or in any call still in progress on this
        lane, are embedded once and share the result.
        """
        self.stats.requests += 1
        self.stats.texts += len(inputs)
        loop = asyncio.get_running_loop()
        futures: list[asyncio.Future[list[float]]] = []
        try:
            for text in inputs:
                key = hashlib.sha256(text.encode("utf-8")).hexdigest()
                existing = self._pending.get(key)
                if existing is not None:
                    self.stats.deduplicated += 1
                    futures.append(existing)
                    continue
                await self._admit()
                # _admit may have yielded: another caller may have queued this text.
                existing = self._pending.get(key)
                if existing is not None:
                    self.stats.deduplicated += 1
                    futures.append(existing)
                    continue
                future: asyncio.Future[list[float]] = loop.create_future()
                self._pending[key] = future
                self._queue.append(_Item(key, text, future, time.monotonic()))
                futures.append(future)
                self._ensure_draining()
        except EmbeddingQueueFullError:
            # Whatever this call already queued still runs; other callers may share it.
            for future in futures:
                future.add_done_callback(_consume_exception)
            raise
        return await asyncio.gather(*futures, return_exceptions=True)

    async def _admit(self) -> None:
        if len(self._queue) < self.config.max_queue:
            return
        if not self.config.wait_when_full:
            self.stats.rejected_full += 1
            raise EmbeddingQueueFullError()
        async with self._space:
            await self._space.wait_for(lambda: len(self._queue) < self.config.max_queue)

    def _ensure_draining(self) -> None:
        if self._drain_task is None or self._drain_task.done():
            self._drain_task = asyncio.get_running_loop().create_task(self._drain())

    async def _drain(self) -> None:
        # A short wait lets requests arriving together share a batch.
        await asyncio.sleep(self.config.window_ms / 1000)
        while self._queue:
            await self._slots.acquire()
            batch = [
                self._queue.popleft()
                for _ in range(min(self.config.max_batch_size, len(self._queue)))
            ]
            async with self._space:
                self._space.notify_all()
            task = asyncio.get_running_loop().create_task(self._run_batch(batch))
            self._batch_tasks.add(task)
            task.add_done_callback(self._batch_done)

    def _batch_done(self, task: asyncio.Task[None]) -> None:
        self._batch_tasks.discard(task)
        self._slots.release()

    async def _run_batch(self, batch: list[_Item]) -> None:
        self.stats.batches += 1
        try:
            await self._embed_or_bisect(batch)
        finally:
            for item in batch:
                self._pending.pop(item.key, None)
                if not item.future.done():  # defensive: never leave a caller hanging
                    item.future.set_exception(EmbeddingError("embedding batch was abandoned"))

    async def _embed_or_bisect(self, batch: list[_Item]) -> None:
        try:
            vectors = await self.backend.embed_batch(
                [item.text for item in batch],
                max_retries=self.config.max_retries,
                timeout=self.config.timeout_seconds,
            )
        except EmbeddingRequestError as exc:
            if exc.status in BISECT_STATUS:
                if len(batch) == 1:
                    self.stats.bad_inputs += 1
                    logger.warning(
                        "embedding input rejected",
                        extra={"status": exc.status, "chars": len(batch[0].text)},
                    )
                    _fail(batch, exc)
                    return
                # One bad input poisons the batch. Halve it until the bad one stands alone.
                self.stats.bisections += 1
                middle = len(batch) // 2
                await self._embed_or_bisect(batch[:middle])
                await self._embed_or_bisect(batch[middle:])
                return
            self.stats.failed_batches += 1
            _fail(batch, exc)
        except Exception as exc:
            self.stats.failed_batches += 1
            _fail(batch, exc)
        else:
            reported = getattr(self.backend, "last_tokens", None)  # read before any await
            if reported is not None:
                chars = sum(len(item.text) for item in batch) or 1
                for item in batch:
                    self._tokens[item.key] = reported * len(item.text) / chars
            for item, vector in zip(batch, vectors, strict=True):
                if not item.future.done():
                    item.future.set_result(vector)

    def take_tokens(self, texts: list[str]) -> float | None:
        """The reported tokens for these texts (each counted once), or None if unreported."""
        found = None
        for text in set(texts):
            share = self._tokens.pop(hashlib.sha256(text.encode("utf-8")).hexdigest(), None)
            if share is not None:
                found = (found or 0.0) + share
        return found


def _fail(batch: list[_Item], exc: BaseException) -> None:
    for item in batch:
        if not item.future.done():
            item.future.set_exception(exc)


def _consume_exception(future: asyncio.Future[Any]) -> None:
    if not future.cancelled():
        future.exception()


# --- the embedder --------------------------------------------------------------


@dataclass
class EmbedOutcome:
    vectors: list[list[float] | None]
    bad_indices: list[int]
    unique_texts: int
    chars: int
    tokens: int | None = None  # as the provider reported them; None when it does not


class Embedder:
    """One backend, two lanes. One instance per event loop (see the gateway)."""

    def __init__(self, backend: EmbeddingBackend, settings: Settings) -> None:
        self.backend = backend
        self.max_chars = settings.embedding_max_chars
        self.dim = settings.embedding_dim
        self.lanes: dict[EmbedLane, LaneScheduler] = {
            lane: LaneScheduler(config, backend)
            for lane, config in lane_configs(settings, backend.name).items()
        }

    async def embed(
        self, texts: list[str], kind: EmbedKind, lane: EmbedLane, task: str | None = None
    ) -> EmbedOutcome:
        vectors: list[list[float] | None] = [None] * len(texts)
        bad: list[int] = []
        positions: list[int] = []
        inputs: list[str] = []
        for index, text in enumerate(texts):
            if not text or not text.strip():
                bad.append(index)  # the server rejects empty input; do not send it
                continue
            positions.append(index)
            # OpenAI's models take plain text for queries and documents alike (B30).
            as_kind = EmbedKind.DOCUMENT if self.backend.name == "openai" else kind
            inputs.append(prepare_input(text, as_kind, self.max_chars, task))

        failure: BaseException | None = None
        tokens: float | None = None
        if inputs:
            results = await self.lanes[lane].submit(inputs)
            tokens = self.lanes[lane].take_tokens(inputs)
            for index, result in zip(positions, results, strict=True):
                if isinstance(result, EmbeddingRequestError) and result.status in BISECT_STATUS:
                    bad.append(index)
                elif isinstance(result, BaseException):
                    failure = failure or result
                else:
                    vectors[index] = result
        if failure is not None:
            raise failure
        return EmbedOutcome(
            vectors=vectors,
            bad_indices=sorted(bad),
            unique_texts=len(set(inputs)),
            chars=sum(len(text) for text in inputs),
            tokens=round(tokens) if tokens is not None else None,
        )

    def stats(self) -> dict[str, dict[str, int | float | str]]:
        return {
            lane.value: scheduler.snapshot().as_dict() for lane, scheduler in self.lanes.items()
        }

    async def aclose(self) -> None:
        await self.backend.aclose()


__all__ = [
    "BISECT_STATUS",
    "RETRYABLE_STATUS",
    "EmbedOutcome",
    "Embedder",
    "EmbeddingBackend",
    "EmbeddingInputError",
    "LaneConfig",
    "LaneScheduler",
    "LaneStats",
    "OpenAIEmbeddingBackend",
    "TeiBackend",
    "lane_configs",
    "prepare_input",
    "query_prefix",
]
