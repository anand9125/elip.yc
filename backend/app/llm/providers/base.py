"""The interface every chat provider implements."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

from app.llm.types import Completion, Message, Usage


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: list[Message]
    purpose: str
    temperature: float | None = None
    max_output_tokens: int | None = None
    reasoning_effort: str | None = None
    timeout: float = 60.0
    # Set for structured output: the schema's name and its strict JSON Schema.
    schema_name: str | None = None
    json_schema: dict[str, Any] | None = None


@dataclass(frozen=True)
class StreamChunk:
    """A piece of streamed text, or the final usage (``text`` empty, ``usage`` set)."""

    text: str = ""
    usage: Usage | None = None
    model: str | None = None


class ChatProvider(Protocol):
    name: str

    async def complete(self, request: ChatRequest) -> Completion:
        """One request, one reply. Raises ``LlmError`` (``retryable`` set) on failure."""
        ...

    def stream(self, request: ChatRequest) -> AsyncIterator[StreamChunk]:
        """Yields text as it arrives, then one chunk carrying the usage."""
        ...
