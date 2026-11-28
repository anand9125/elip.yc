"""The gateway: the only way the codebase talks to an LLM or the embedding server.

Four calls: :func:`chat`, :func:`chat_stream`, :func:`structured`,
:func:`embed`. Every call has a timeout, retries with jitter, and writes one
``llm_calls`` row.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Sequence
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ValidationError

from app.contracts.enums import LlmCallKind, LlmCallStatus
from app.core.config import Settings, get_settings
from app.llm import budget, cache
from app.llm.embeddings import Embedder, EmbeddingBackend, OpenAIEmbeddingBackend, TeiBackend
from app.llm.errors import EmbeddingInputError, LlmError, StructuredOutputError
from app.llm.fake import FAKE_EMBEDDING_MODEL, FakeChatProvider, FakeEmbeddingBackend
from app.llm.pricing import cost_usd
from app.llm.providers.base import ChatProvider, ChatRequest
from app.llm.recorder import CallRecord, record_call, request_hash
from app.llm.retry import backoff_seconds
from app.llm.schema import strict_json_schema
from app.llm.types import (
    Completion,
    EmbeddingSpec,
    EmbedKind,
    EmbedLane,
    Message,
    ModelTier,
    Usage,
)

logger = logging.getLogger(__name__)

# The fake chat provider is a module-level object so tests can register replies
# on it (``from app.llm import fake_llm``) whether or not it is the active one.
fake_llm = FakeChatProvider()

_chat_provider: ChatProvider | None = None
_embedder: Embedder | None = None
_embedder_loop: asyncio.AbstractEventLoop | None = None
_embedding_backend_override: EmbeddingBackend | None = None


# --- provider wiring -----------------------------------------------------------


def get_chat_provider() -> ChatProvider:
    global _chat_provider
    if _chat_provider is None:
        settings = get_settings()
        if settings.llm_provider == "fake":
            _chat_provider = fake_llm
        else:
            from app.llm.providers.openai_provider import OpenAIProvider

            key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
            _chat_provider = OpenAIProvider(key, base_url=settings.openai_base_url)
    return _chat_provider


def set_chat_provider(provider: ChatProvider | None) -> None:
    """Replace the chat provider (tests). None goes back to the configured one."""
    global _chat_provider
    _chat_provider = provider


def set_embedding_backend(backend: EmbeddingBackend | None) -> None:
    """Replace the embedding backend (tests). None goes back to the configured one."""
    global _embedding_backend_override, _embedder, _embedder_loop
    _embedding_backend_override = backend
    _embedder = None
    _embedder_loop = None


def _build_backend(settings: Settings) -> EmbeddingBackend:
    if _embedding_backend_override is not None:
        return _embedding_backend_override
    if settings.embedding_provider == "fake":
        return FakeEmbeddingBackend(settings.embedding_dim)
    if settings.embedding_provider == "openai":
        openai_key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
        return OpenAIEmbeddingBackend(
            openai_key,
            model=settings.embedding_openai_model,
            dim=settings.embedding_dim,
            base_url=settings.openai_base_url,
            timeout=settings.embedding_timeout_seconds,
        )
    key = settings.embedding_api_key.get_secret_value() if settings.embedding_api_key else None
    return TeiBackend(
        settings.embedding_url,
        model=settings.embedding_model,
        dim=settings.embedding_dim,
        api_key=key,
        timeout=settings.embedding_timeout_seconds,
    )


def get_embedder() -> Embedder:
    """The embedder for the running event loop. Its queues belong to that loop."""
    global _embedder, _embedder_loop
    loop = asyncio.get_running_loop()
    if _embedder is None or _embedder_loop is not loop:
        settings = get_settings()
        _embedder = Embedder(_build_backend(settings), settings)
        _embedder_loop = loop
    return _embedder


def embedding_spec() -> EmbeddingSpec:
    """What to write in the ``embedding_model`` / ``embedding_version`` /
    ``embedding_dim`` columns beside a vector produced now."""
    settings = get_settings()
    version = settings.embedding_version
    if _embedding_backend_override is not None:
        provider, model = _embedding_backend_override.name, _embedding_backend_override.model
    elif settings.embedding_provider == "fake":
        provider, model = "fake", FAKE_EMBEDDING_MODEL
    elif settings.embedding_provider == "openai":
        provider, model = "openai", f"openai/{settings.embedding_openai_model}"
    else:
        provider, model = "tei", settings.embedding_model
    if provider == "openai":
        version = settings.embedding_openai_version
    return EmbeddingSpec(
        provider=provider,
        model=model,
        version=version,
        dim=settings.embedding_dim,
    )


def embedding_stats() -> dict[str, dict[str, int | float | str]]:
    """Queue pressure and totals for each lane (queued texts, oldest wait, ...)."""
    return _embedder.stats() if _embedder is not None else {}


def resolve_model(model: ModelTier | str) -> str:
    """``"smart"`` and ``"fast"`` map to the configured models; anything else is a model name."""
    settings = get_settings()
    if model == ModelTier.SMART:
        return settings.llm_model_smart
    if model == ModelTier.FAST:
        return settings.llm_model_fast
    return str(model)


# --- chat ----------------------------------------------------------------------


def _request(
    messages: Sequence[Message],
    *,
    purpose: str,
    model: ModelTier | str,
    temperature: float | None,
    max_output_tokens: int | None,
    reasoning_effort: str | None,
    timeout: float | None,
    schema: type[BaseModel] | None = None,
) -> ChatRequest:
    settings = get_settings()
    return ChatRequest(
        model=resolve_model(model),
        messages=list(messages),
        purpose=purpose,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        reasoning_effort=reasoning_effort,
        timeout=timeout if timeout is not None else settings.llm_timeout_seconds,
        schema_name=schema.__name__ if schema is not None else None,
        json_schema=strict_json_schema(schema) if schema is not None else None,
    )


def _hash(kind: LlmCallKind, request: ChatRequest, prompt_version: str | None) -> str:
    payload: dict[str, Any] = {
        "messages": request.messages,
        "temperature": request.temperature,
        "max_output_tokens": request.max_output_tokens,
        "reasoning_effort": request.reasoning_effort,
        "schema": request.schema_name,
    }
    return request_hash(kind, request.model, prompt_version, payload)


async def _complete_with_retries(
    provider: ChatProvider, request: ChatRequest
) -> tuple[Completion, int]:
    """Call the provider, retrying transient failures. Returns the reply and the attempts used."""
    max_retries = get_settings().llm_max_retries
    attempt = 0
    while True:
        attempt += 1
        await budget.check(provider.name, request.purpose)  # every attempt is a paid call
        try:
            return await provider.complete(request), attempt
        except LlmError as exc:
            if not exc.retryable or attempt > max_retries:
                exc.attempts = attempt
                raise
            delay = backoff_seconds(attempt)
            logger.warning(
                "llm call failed; retrying",
                extra={"purpose": request.purpose, "attempt": attempt, "delay_s": round(delay, 2)},
            )
            await asyncio.sleep(delay)


async def _cached(record: CallRecord) -> str | None:
    """The cached reply for this call, or None. On a hit the row is marked cached, cost 0."""
    if not cache.allows(record.purpose):
        return None
    hit = await cache.lookup(record.request_hash)
    if hit is None:
        return None
    record.cost_usd = Decimal(0)
    record.usage = Usage(input_tokens=0, output_tokens=0, cached_input_tokens=0)
    record.attempts = 0
    record.meta.update(
        cached=True,
        cached_from=hit.created_at.isoformat(),
        original_input_tokens=hit.usage.input_tokens,
        original_output_tokens=hit.usage.output_tokens,
        original_cost_usd=str(hit.original_cost_usd) if hit.original_cost_usd is not None else None,
    )
    return hit.response


async def _remember(record: CallRecord, response: str) -> None:
    if cache.allows(record.purpose):
        await cache.store(
            record.request_hash,
            kind=record.kind.value,
            purpose=record.purpose,
            model=record.model,
            prompt_version=record.prompt_version,
            response=response,
            usage=record.usage,
            cost_usd=cost_usd(record.model, record.usage),
        )


def _add(a: Usage, b: Usage) -> Usage:
    def total(x: int | None, y: int | None) -> int | None:
        return None if x is None and y is None else (x or 0) + (y or 0)

    return Usage(
        input_tokens=total(a.input_tokens, b.input_tokens),
        output_tokens=total(a.output_tokens, b.output_tokens),
        cached_input_tokens=total(a.cached_input_tokens, b.cached_input_tokens),
    )


async def chat(
    messages: Sequence[Message],
    *,
    purpose: str,
    model: ModelTier | str = ModelTier.SMART,
    prompt_version: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> str:
    """Messages in, text out.

    ``purpose`` names the call site (``"agent.reply"``); it is stored on the
    ``llm_calls`` row and is how costs are grouped. ``model`` is a tier
    (``"smart"`` or ``"fast"``) or an explicit model name.

    Raises ``LlmError`` when the provider fails after the retries.
    """
    provider = get_chat_provider()
    request = _request(
        messages,
        purpose=purpose,
        model=model,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        reasoning_effort=reasoning_effort,
        timeout=timeout,
    )
    record = CallRecord(
        kind=LlmCallKind.CHAT,
        purpose=purpose,
        provider=provider.name,
        model=request.model,
        prompt_version=prompt_version,
        request_hash=_hash(LlmCallKind.CHAT, request, prompt_version),
    )
    started = time.perf_counter()
    try:
        cached = await _cached(record)
        if cached is not None:
            return cached
        completion, record.attempts = await _complete_with_retries(provider, request)
    except LlmError as exc:
        record.status, record.error = LlmCallStatus.ERROR, str(exc)
        record.attempts = exc.attempts
        raise
    else:
        record.usage = completion.usage
        await _remember(record, completion.text)
        return completion.text
    finally:
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        await record_call(record)


async def chat_stream(
    messages: Sequence[Message],
    *,
    purpose: str,
    model: ModelTier | str = ModelTier.SMART,
    prompt_version: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> AsyncIterator[str]:
    """Like :func:`chat`, but yields the text piece by piece as it arrives.

    A failure before the first piece is retried; after the first piece it is
    raised, because the caller has already shown part of the reply. The
    ``llm_calls`` row is written when the stream ends, however it ends.
    """
    provider = get_chat_provider()
    request = _request(
        messages,
        purpose=purpose,
        model=model,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        reasoning_effort=reasoning_effort,
        timeout=timeout,
    )
    record = CallRecord(
        kind=LlmCallKind.CHAT,
        purpose=purpose,
        provider=provider.name,
        model=request.model,
        prompt_version=prompt_version,
        request_hash=_hash(LlmCallKind.CHAT, request, prompt_version),
        meta={"stream": True},
    )
    max_retries = get_settings().llm_max_retries
    started = time.perf_counter()
    attempt = 0
    try:
        while True:
            attempt += 1
            sent_any = False
            try:
                await budget.check(provider.name, purpose)
                async for chunk in provider.stream(request):
                    if chunk.usage is not None:
                        record.usage = chunk.usage
                    if chunk.text:
                        sent_any = True
                        yield chunk.text
                return
            except LlmError as exc:
                if sent_any or not exc.retryable or attempt > max_retries:
                    record.status, record.error = LlmCallStatus.ERROR, str(exc)
                    raise
                await asyncio.sleep(backoff_seconds(attempt))
    finally:
        record.attempts = attempt
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        await record_call(record)


def _repair_messages(
    messages: Sequence[Message], bad_output: str, error: ValidationError
) -> list[Message]:
    problems = "; ".join(
        f"{'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}"
        for err in error.errors()[:10]
    )
    return [
        *messages,
        {"role": "assistant", "content": bad_output},
        {
            "role": "user",
            "content": (
                "That output did not pass validation. Problems: "
                f"{problems}. Return the corrected JSON only, following the schema exactly."
            ),
        },
    ]


async def structured[T: BaseModel](
    messages: Sequence[Message],
    schema: type[T],
    *,
    purpose: str,
    model: ModelTier | str = ModelTier.SMART,
    prompt_version: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> T:
    """Messages and a Pydantic model in, a validated instance out.

    The provider is asked for JSON that follows the model's schema. The reply
    is validated here, including the model's own validators. If it fails, the
    model is shown its output and the errors and asked once more (one repair
    retry). Both attempts are recorded in the one ``llm_calls`` row.

    Raises ``StructuredOutputError`` when the second reply is still invalid,
    and ``LlmError`` when the provider fails.
    """
    provider = get_chat_provider()
    if isinstance(provider, FakeChatProvider):
        provider.expect_schema(purpose, schema)
    request = _request(
        messages,
        purpose=purpose,
        model=model,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        reasoning_effort=reasoning_effort,
        timeout=timeout,
        schema=schema,
    )
    record = CallRecord(
        kind=LlmCallKind.STRUCTURED,
        purpose=purpose,
        provider=provider.name,
        model=request.model,
        prompt_version=prompt_version,
        request_hash=_hash(LlmCallKind.STRUCTURED, request, prompt_version),
        meta={"schema": schema.__name__, "repaired": False},
    )
    started = time.perf_counter()
    attempts = 0
    try:
        cached = await _cached(record)
        if cached is not None:
            try:
                return schema.model_validate_json(cached)
            except ValidationError:
                # The schema changed under the same name: ignore the entry and call.
                logger.warning("cached reply no longer validates", extra={"purpose": purpose})
                record.cost_usd, record.usage, record.attempts = None, Usage(), 1
                record.meta = {"schema": schema.__name__, "repaired": False}
        completion, used = await _complete_with_retries(provider, request)
        attempts += used
        record.usage = completion.usage
        try:
            result = schema.model_validate_json(completion.text)
            await _remember(record, completion.text)
            return result
        except ValidationError as first_error:
            logger.warning(
                "structured output failed validation; asking for a repair",
                extra={"purpose": purpose, "schema": schema.__name__},
            )
            record.meta["repaired"] = True
            repair = _request(
                _repair_messages(messages, completion.text, first_error),
                purpose=purpose,
                model=model,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                reasoning_effort=reasoning_effort,
                timeout=timeout,
                schema=schema,
            )
            second, used = await _complete_with_retries(provider, repair)
            attempts += used
            record.usage = _add(record.usage, second.usage)
            try:
                repaired = schema.model_validate_json(second.text)
                await _remember(record, second.text)
                return repaired
            except ValidationError as second_error:
                raise StructuredOutputError(
                    f"{schema.__name__} did not validate after one repair: "
                    f"{second_error.error_count()} error(s)"
                ) from second_error
    except LlmError as exc:
        record.status, record.error = LlmCallStatus.ERROR, str(exc)
        if not isinstance(exc, StructuredOutputError):
            attempts += exc.attempts  # the provider attempts that led to the failure
        raise
    finally:
        if not record.meta.get("cached"):
            record.attempts = max(attempts, 1)
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        await record_call(record)


# --- embeddings ------------------------------------------------------------------


async def embed(
    texts: Sequence[str],
    kind: EmbedKind | str,
    lane: EmbedLane | str,
    *,
    purpose: str = "embed",
    task: str | None = None,
) -> list[list[float]]:
    """One 768-dimension unit vector per text, in order.

    ``kind`` is ``"document"`` for stored text (jobs, profiles), sent as is,
    or ``"query"`` for a search, sent as ``Instruct: <task>\nQuery: <text>``
    (decision B27). ``task`` defaults to ``JOB_SEARCH_TASK``; use
    ``PEOPLE_SEARCH_TASK`` to find people. ``lane`` is ``"interactive"`` when a user is waiting or ``"bulk"``
    for ingestion and backfills.

    Raises ``EmbeddingInputError`` when some texts cannot be embedded (empty,
    or rejected by the server); its ``indices`` name them and its ``vectors``
    hold the rest. Raises ``EmbeddingQueueFullError`` when the interactive lane
    is full, and ``EmbeddingError`` when the server fails after the retries.
    """
    kind = EmbedKind(kind)
    lane = EmbedLane(lane)
    items = list(texts)
    if not items:
        return []

    embedder = get_embedder()
    spec = embedding_spec()
    record = CallRecord(
        kind=LlmCallKind.EMBED,
        purpose=purpose,
        provider=spec.provider,
        model=spec.model,
        prompt_version=spec.version,
        request_hash=request_hash(
            LlmCallKind.EMBED,
            spec.model,
            spec.version,
            {"kind": kind.value, "task": task, "texts": items},
        ),
        meta={"lane": lane.value, "kind": kind.value, "texts": len(items), "dim": spec.dim},
    )
    started = time.perf_counter()
    try:
        await budget.check(embedder.backend.name, purpose)
        outcome = await embedder.embed(items, kind, lane, task)
        record.meta.update(
            unique_texts=outcome.unique_texts,
            chars=outcome.chars,
            bad_inputs=len(outcome.bad_indices),
            tokens_estimated=True,
        )
        # OpenAI reports tokens; TEI does not (about three characters per token).
        if outcome.tokens is not None:
            record.usage = Usage(input_tokens=outcome.tokens)
            record.meta["tokens_estimated"] = False
        else:
            record.usage = Usage(input_tokens=outcome.chars // 3)
        if outcome.bad_indices:
            raise EmbeddingInputError(outcome.bad_indices, outcome.vectors)
        return [vector for vector in outcome.vectors if vector is not None]
    except Exception as exc:
        record.status, record.error = LlmCallStatus.ERROR, str(exc)
        raise
    finally:
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        await record_call(record)
