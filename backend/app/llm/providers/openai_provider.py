"""OpenAI, through the official SDK and the Responses API.

The SDK's own retries are turned off: the gateway retries, so every attempt is
counted and backed off the same way for every provider.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx2
import openai
from openai import AsyncOpenAI

from app.llm.errors import LlmConfigError, LlmError
from app.llm.providers.base import ChatRequest, StreamChunk
from app.llm.types import Completion, Usage

_RETRYABLE = (
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.InternalServerError,
    openai.ConflictError,
)


def _usage(raw: Any) -> Usage:
    if raw is None:
        return Usage()
    details = getattr(raw, "input_tokens_details", None)
    return Usage(
        input_tokens=getattr(raw, "input_tokens", None),
        output_tokens=getattr(raw, "output_tokens", None),
        cached_input_tokens=getattr(details, "cached_tokens", None) if details else None,
    )


def _translate(exc: openai.OpenAIError) -> LlmError:
    retryable = isinstance(exc, _RETRYABLE)
    status = getattr(exc, "status_code", None)
    label = f"OpenAI {status}" if status else f"OpenAI {type(exc).__name__}"
    error = LlmError(f"{label}: {exc}", retryable=retryable)
    error.__cause__ = exc
    return error


class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str | None = None,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise LlmConfigError(
                "OPENAI_API_KEY is not set. Set it in .env, or set LLM_PROVIDER=fake."
            )
        self._client = AsyncOpenAI(
            api_key=api_key, base_url=base_url, max_retries=0, http_client=http_client
        )

    def _params(self, request: ChatRequest) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": request.model,
            "input": [dict(message) for message in request.messages],
            "store": False,
            "timeout": request.timeout,
        }
        if request.temperature is not None:
            params["temperature"] = request.temperature
        if request.max_output_tokens is not None:
            params["max_output_tokens"] = request.max_output_tokens
        if request.reasoning_effort is not None:
            params["reasoning"] = {"effort": request.reasoning_effort}
        if request.json_schema is not None:
            params["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": request.schema_name or "output",
                    "schema": request.json_schema,
                    "strict": True,
                }
            }
        return params

    async def complete(self, request: ChatRequest) -> Completion:
        try:
            response = await self._client.responses.create(**self._params(request))
        except openai.OpenAIError as exc:
            raise _translate(exc) from exc
        if response.status == "incomplete":
            reason = getattr(response.incomplete_details, "reason", None) or "unknown"
            raise LlmError(f"OpenAI returned an incomplete response ({reason}).")
        return Completion(
            text=response.output_text,
            model=response.model or request.model,
            usage=_usage(response.usage),
        )

    async def stream(self, request: ChatRequest) -> AsyncIterator[StreamChunk]:
        try:
            events = await self._client.responses.create(**self._params(request), stream=True)
            async for event in events:
                if event.type == "response.output_text.delta":
                    yield StreamChunk(text=event.delta)
                elif event.type == "response.completed":
                    yield StreamChunk(
                        usage=_usage(event.response.usage),
                        model=event.response.model or request.model,
                    )
                elif event.type in ("response.failed", "response.incomplete", "error"):
                    raise LlmError(f"OpenAI stream ended with {event.type}.")
        except openai.OpenAIError as exc:
            raise _translate(exc) from exc
