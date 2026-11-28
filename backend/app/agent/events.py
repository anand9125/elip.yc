"""The agent's stream events and their server-sent-event encoding.

Each event is sent as::

    event: <type>
    data: <one line of JSON, which also carries "type">

The chat screen is built from these shapes; change them only with a new
report entry.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.agent.loop import ToolResultEvent
from app.agent.ports import MemoryResult
from app.llm.tools import ToolCall

EVENT_TYPES = (
    "message_start",
    "memory_update",
    "text_delta",
    "tool_call",
    "tool_result",
    "error",
    "message_end",
)


def message_start(
    conversation_id: uuid.UUID, user_message_id: uuid.UUID, message_id: uuid.UUID
) -> dict[str, Any]:
    return {
        "type": "message_start",
        "conversation_id": str(conversation_id),
        "user_message_id": str(user_message_id),
        "message_id": str(message_id),
    }


def memory_update(result: MemoryResult) -> dict[str, Any]:
    return {"type": "memory_update", **result.as_json()}


def text_delta(text: str) -> dict[str, Any]:
    return {"type": "text_delta", "text": text}


def tool_call(call: ToolCall) -> dict[str, Any]:
    return {
        "type": "tool_call",
        "call_id": call.call_id,
        "name": call.name,
        "arguments": call.arguments,
    }


def tool_result(event: ToolResultEvent) -> dict[str, Any]:
    return {
        "type": "tool_result",
        "call_id": event.call.call_id,
        "name": event.call.name,
        **event.outcome.as_json(),
    }


def error(code: str, message: str) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message}


def message_end(
    message_id: uuid.UUID, stop_reason: str, input_tokens: int, output_tokens: int
) -> dict[str, Any]:
    return {
        "type": "message_end",
        "message_id": str(message_id),
        "stop_reason": stop_reason,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }


def encode(event: dict[str, Any]) -> str:
    data = json.dumps(event, ensure_ascii=False, default=str)
    return f"event: {event['type']}\ndata: {data}\n\n"


def decode(body: str) -> list[dict[str, Any]]:
    """Parse a whole SSE body back into events (tests, the eval tools)."""
    out: list[dict[str, Any]] = []
    for block in body.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[len("data: ") :]))
    return out
