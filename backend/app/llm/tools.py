"""Streaming chat with tools: text deltas and tool calls, through the gateway's path.

The agent loop uses this one call::

    from app.llm import tools

    async for event in tools.stream_with_tools(items, specs, purpose="agent.turn"):
        if isinstance(event, tools.TextDelta): ...
        elif isinstance(event, tools.ToolCall): ...
        elif isinstance(event, tools.StreamEnd): ...   # usage for the round

``items`` is the conversation: plain messages (``{"role", "content"}``) plus
the tool calls the model made and their results (:func:`tool_call_item`,
:func:`tool_result_item`). One call is one model round: the caller runs the
tools it got back and calls again with the results appended.

Same path as :func:`app.llm.chat_stream`: the configured provider, a timeout,
retries with jitter before the first piece, and one ``llm_calls`` row per
round (kind ``chat``, ``meta.stream`` and ``meta.tools`` set), so the cost
report counts it like any other call.

The fake provider (``LLM_PROVIDER=fake``, and every test) is :data:`fake_tools`.
Tests script it per purpose::

    tools.fake_tools.on_round("agent.turn", lambda items, specs: [tools.ToolCall(...)])

Every attempt with a real provider first passes ``budget.check`` (decision
A18); ``record_call`` adds its cost to the shared ledger.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import time
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol, TypedDict

from app.contracts.enums import LlmCallKind, LlmCallStatus
from app.core.config import get_settings
from app.llm import budget
from app.llm.errors import LlmConfigError, LlmError
from app.llm.recorder import CallRecord, record_call, request_hash
from app.llm.retry import backoff_seconds
from app.llm.types import ModelTier, Usage

logger = logging.getLogger(__name__)


# --- types -----------------------------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    """One tool the model may call. ``parameters`` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict[str, Any]


class TextItem(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class ToolCallItem(TypedDict):
    type: Literal["tool_call"]
    call_id: str
    name: str
    arguments: str  # JSON text, as the model wrote it


class ToolResultItem(TypedDict):
    type: Literal["tool_result"]
    call_id: str
    output: str  # JSON text


Item = TextItem | ToolCallItem | ToolResultItem


def text_item(role: Literal["system", "user", "assistant"], content: str) -> TextItem:
    return {"role": role, "content": content}


def tool_call_item(call: ToolCall) -> ToolCallItem:
    return {
        "type": "tool_call",
        "call_id": call.call_id,
        "name": call.name,
        "arguments": call.raw_arguments,
    }


def tool_result_item(call_id: str, output: Any) -> ToolResultItem:
    text = output if isinstance(output, str) else json.dumps(output, default=str)
    return {"type": "tool_result", "call_id": call_id, "output": text}


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolCall:
    """A complete tool call. ``arguments`` is the parsed JSON (``{}`` when it did not parse)."""

    call_id: str
    name: str
    raw_arguments: str = "{}"
    arguments: dict[str, Any] = field(default_factory=dict)
    arguments_error: str | None = None  # set when ``raw_arguments`` is not a JSON object

    @classmethod
    def parse(cls, call_id: str, name: str, raw_arguments: str) -> ToolCall:
        try:
            value = json.loads(raw_arguments or "{}")
        except json.JSONDecodeError as exc:
            return cls(call_id, name, raw_arguments, {}, f"arguments are not JSON: {exc.msg}")
        if not isinstance(value, dict):
            return cls(call_id, name, raw_arguments, {}, "arguments must be a JSON object")
        return cls(call_id, name, raw_arguments, value)


@dataclass(frozen=True)
class StreamEnd:
    """The last event of a round: what it cost."""

    usage: Usage
    model: str


ToolEvent = TextDelta | ToolCall | StreamEnd


@dataclass(frozen=True)
class ToolChatRequest:
    model: str
    items: list[Item]
    tools: list[ToolSpec]
    purpose: str
    temperature: float | None = None
    max_output_tokens: int | None = None
    reasoning_effort: str | None = None
    timeout: float = 60.0


class ToolChatProvider(Protocol):
    name: str

    def stream_tools(self, request: ToolChatRequest) -> AsyncIterator[ToolEvent]:
        """Text deltas and tool calls as they complete, then one ``StreamEnd``."""
        ...


# --- the fake provider -------------------------------------------------------------


Scripted = TextDelta | ToolCall | str
Script = Callable[[list[Item], list[ToolSpec]], Sequence[Scripted]]


def _estimate(text: str) -> int:
    return max(1, len(text) // 4)


class FakeToolProvider:
    """Deterministic tool-calling replies, scripted per purpose.

    A script is a function of the items and the offered tools that returns
    what the model "says" this round: strings and ``TextDelta`` are text
    (split into words so streaming is exercised), ``ToolCall`` is a call.
    Without a script the reply is plain text and no tool is called.
    ``fail_next`` makes the next rounds raise, for retry and error tests.
    """

    name = "fake"

    def __init__(self) -> None:
        self._scripts: dict[str, Script] = {}
        self.requests: list[ToolChatRequest] = []
        self._failures: list[LlmError] = []

    def reset(self) -> None:
        self._scripts.clear()
        self.requests.clear()
        self._failures.clear()

    def on_round(self, purpose: str, script: Script) -> None:
        self._scripts[purpose] = script

    def fail_next(self, error: LlmError, times: int = 1) -> None:
        self._failures.extend([error] * times)

    async def stream_tools(self, request: ToolChatRequest) -> AsyncIterator[ToolEvent]:
        self.requests.append(request)
        if self._failures:
            raise self._failures.pop(0)
        script = self._scripts.get(request.purpose)
        if script is None:
            outputs: Sequence[Scripted] = ["fake reply"]
        else:
            outputs = script(list(request.items), list(request.tools))
        out_tokens = 0
        for output in outputs:
            if isinstance(output, ToolCall):
                out_tokens += _estimate(output.raw_arguments) + 5
                yield output
                continue
            text = output.text if isinstance(output, TextDelta) else output
            out_tokens += _estimate(text)
            words = text.split(" ")
            for i, word in enumerate(words):
                yield TextDelta(word if i == len(words) - 1 else word + " ")
        in_tokens = sum(_estimate(json.dumps(item)) for item in request.items)
        in_tokens += sum(_estimate(json.dumps(spec.parameters)) for spec in request.tools)
        yield StreamEnd(Usage(input_tokens=in_tokens, output_tokens=out_tokens), request.model)


fake_tools = FakeToolProvider()


# --- OpenAI ------------------------------------------------------------------------


class OpenAIToolProvider:
    """The Responses API with function tools, streamed. The SDK's retries are off."""

    name = "openai"

    def __init__(self, api_key: str | None, *, base_url: str | None = None) -> None:
        if not api_key:
            raise LlmConfigError(
                "OPENAI_API_KEY is not set. Set it in .env, or set LLM_PROVIDER=fake."
            )
        from openai import AsyncOpenAI

        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url, max_retries=0)

    @staticmethod
    def _input(items: list[Item]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for raw in items:
            item: dict[str, Any] = dict(raw)
            if "role" in item:
                out.append({"role": item["role"], "content": item["content"]})
            elif item["type"] == "tool_call":
                out.append(
                    {
                        "type": "function_call",
                        "call_id": item["call_id"],
                        "name": item["name"],
                        "arguments": item["arguments"],
                    }
                )
            else:
                out.append(
                    {
                        "type": "function_call_output",
                        "call_id": item["call_id"],
                        "output": item["output"],
                    }
                )
        return out

    def _params(self, request: ToolChatRequest) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": request.model,
            "input": self._input(request.items),
            "store": False,
            "timeout": request.timeout,
        }
        if request.tools:
            params["tools"] = [
                {
                    "type": "function",
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.parameters,
                    "strict": False,
                }
                for spec in request.tools
            ]
        if request.temperature is not None:
            params["temperature"] = request.temperature
        if request.max_output_tokens is not None:
            params["max_output_tokens"] = request.max_output_tokens
        if request.reasoning_effort is not None:
            params["reasoning"] = {"effort": request.reasoning_effort}
        return params

    async def stream_tools(self, request: ToolChatRequest) -> AsyncIterator[ToolEvent]:
        import openai

        from app.llm.providers.openai_provider import _translate, _usage

        try:
            events: Any = await self._client.responses.create(**self._params(request), stream=True)
            async for event in events:
                kind = event.type
                if kind == "response.output_text.delta":
                    yield TextDelta(event.delta)
                elif kind == "response.output_item.done":
                    item = event.item
                    if getattr(item, "type", None) == "function_call":
                        yield ToolCall.parse(item.call_id, item.name, item.arguments or "{}")
                elif kind == "response.completed":
                    yield StreamEnd(
                        _usage(event.response.usage), event.response.model or request.model
                    )
                elif kind in ("response.failed", "response.incomplete", "error"):
                    raise LlmError(f"OpenAI stream ended with {kind}.")
        except openai.OpenAIError as exc:
            raise _translate(exc) from exc


# --- wiring ------------------------------------------------------------------------


_provider: ToolChatProvider | None = None
_scoped: ContextVar[ToolChatProvider | None] = ContextVar("tool_provider", default=None)


def guard_available() -> bool:
    """True when the spending guard module is on this branch."""
    return importlib.util.find_spec("app.llm.budget") is not None


def get_tool_provider() -> ToolChatProvider:
    global _provider
    scoped = _scoped.get()
    if scoped is not None:
        return scoped
    if _provider is None:
        settings = get_settings()
        if settings.llm_provider == "fake":
            _provider = fake_tools
        else:
            if not guard_available():
                raise LlmConfigError(
                    "Real tool calls are disabled until the spending guard "
                    "(app/llm/budget.py) is merged. Set LLM_PROVIDER=fake."
                )
            key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
            _provider = OpenAIToolProvider(key, base_url=settings.openai_base_url)
    return _provider


def set_tool_provider(provider: ToolChatProvider | None) -> None:
    """Replace the provider (tests, the eval stub). None goes back to the configured one."""
    global _provider
    _provider = provider


@contextmanager
def use_tool_provider(provider: ToolChatProvider) -> Iterator[None]:
    """Use ``provider`` for calls in this block, in this task only (the eval stub)."""
    token = _scoped.set(provider)
    try:
        yield
    finally:
        _scoped.reset(token)


def _resolve(model: ModelTier | str) -> str:
    settings = get_settings()
    if model == ModelTier.SMART:
        return settings.llm_model_smart
    if model == ModelTier.FAST:
        return settings.llm_model_fast
    return str(model)


async def stream_with_tools(
    items: Sequence[Item],
    tools: Sequence[ToolSpec],
    *,
    purpose: str,
    model: ModelTier | str = ModelTier.SMART,
    prompt_version: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> AsyncIterator[ToolEvent]:
    """One model round: yields ``TextDelta`` and ``ToolCall`` as they arrive, then ``StreamEnd``.

    A failure before the first event is retried; after it, it is raised,
    because the caller has already shown or acted on part of the round. The
    ``llm_calls`` row is written when the round ends, however it ends.
    Always ends with exactly one ``StreamEnd`` when it does not raise.
    """
    settings = get_settings()
    provider = get_tool_provider()
    request = ToolChatRequest(
        model=_resolve(model),
        items=list(items),
        tools=list(tools),
        purpose=purpose,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        reasoning_effort=reasoning_effort,
        timeout=timeout if timeout is not None else settings.llm_timeout_seconds,
    )
    payload = {
        "items": request.items,
        "tools": [(t.name, t.description, t.parameters) for t in request.tools],
        "temperature": temperature,
        "max_output_tokens": max_output_tokens,
        "reasoning_effort": reasoning_effort,
    }
    record = CallRecord(
        kind=LlmCallKind.CHAT,
        purpose=purpose,
        provider=provider.name,
        model=request.model,
        prompt_version=prompt_version,
        request_hash=request_hash(LlmCallKind.CHAT, request.model, prompt_version, payload),
        meta={"stream": True, "tools": [t.name for t in request.tools]},
    )
    if provider.name == "fake":
        record.cost_usd = Decimal(0)  # nothing was spent; keep fake rounds out of the money
    started = time.perf_counter()
    attempt = 0
    calls = 0
    try:
        while True:
            attempt += 1
            sent_any = False
            ended = False
            try:
                await budget.check(provider.name, purpose)  # every attempt is a paid call
                async for event in provider.stream_tools(request):
                    if isinstance(event, StreamEnd):
                        record.usage = event.usage
                        ended = True
                        continue
                    sent_any = True
                    if isinstance(event, ToolCall):
                        calls += 1
                    yield event
                yield StreamEnd(record.usage, request.model)
                if not ended:
                    logger.warning("tool stream ended without usage", extra={"purpose": purpose})
                return
            except LlmError as exc:
                if sent_any or not exc.retryable or attempt > settings.llm_max_retries:
                    record.status, record.error = LlmCallStatus.ERROR, str(exc)
                    exc.attempts = attempt
                    raise
                await asyncio.sleep(backoff_seconds(attempt))
    finally:
        record.attempts = attempt
        record.meta["tool_calls"] = calls
        record.latency_ms = int((time.perf_counter() - started) * 1000)
        await record_call(record)
