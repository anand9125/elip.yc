"""The agent loop: model rounds and tool results until the model answers.

It knows nothing about the database or HTTP. It takes the system prompt, the
conversation so far and the new message, a tool box, and yields events. The
caller (``service.py``) stores the rounds and streams the events.

Limits per turn: at most ``MAX_TOOL_ROUNDS`` rounds may call tools; the round
after that is offered no tools, so the model has to answer with what it has.
When the turn's tokens pass ``MAX_TURN_TOKENS`` the loop stops after the
current round.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from app.agent.toolbox import ToolBox, ToolOutcome
from app.llm import tools as llm_tools
from app.llm.tools import Item, StreamEnd, TextDelta, ToolCall
from app.llm.types import ModelTier

PURPOSE = "agent.turn"
MAX_TOOL_ROUNDS = 5
MAX_TURN_TOKENS = 60_000
MAX_CALLS_PER_ROUND = 6

ROUND_CAP_NOTE = (
    "You have used every tool round for this message. Do not ask for more tools. "
    "Answer now, using only the tool results above, and say plainly what you could not finish."
)
TOKEN_CAP_TEXT = "I had to stop here because this answer was getting too long. Ask me to go on."

StopReason = Literal["done", "round_cap", "token_cap"]


@dataclass(frozen=True)
class ToolResultEvent:
    call: ToolCall
    outcome: ToolOutcome


@dataclass(frozen=True)
class RoundDone:
    """One model round, for storing: its text, its calls and their results."""

    index: int
    text: str
    calls: list[ToolCall]
    results: list[ToolResultEvent]
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class TurnDone:
    stop_reason: StopReason
    text: str  # the final answer's text (the last round's)
    input_tokens: int
    output_tokens: int
    rounds: int


LoopEvent = TextDelta | ToolCall | ToolResultEvent | RoundDone | TurnDone


@dataclass
class LoopLimits:
    max_tool_rounds: int = MAX_TOOL_ROUNDS
    max_turn_tokens: int = MAX_TURN_TOKENS
    max_calls_per_round: int = MAX_CALLS_PER_ROUND


@dataclass
class TurnInput:
    system_prompt: str
    history: list[Item]
    user_text: str
    prompt_version: str | None = None
    model: ModelTier | str = ModelTier.SMART
    limits: LoopLimits = field(default_factory=LoopLimits)
    purpose: str = PURPOSE  # P3-S6: the company agent records its rounds as its own purpose


def result_json(outcome: ToolOutcome) -> str:
    return json.dumps(outcome.as_json(), default=str, ensure_ascii=False)


async def run_turn(turn: TurnInput, toolbox: ToolBox) -> AsyncIterator[LoopEvent]:
    """Yields text deltas, tool calls, tool results, one ``RoundDone`` per round and,
    last, one ``TurnDone``. Raises ``LlmError`` when the model fails."""
    items: list[Item] = [
        llm_tools.text_item("system", turn.system_prompt),
        *turn.history,
        llm_tools.text_item("user", turn.user_text),
    ]
    specs = toolbox.specs()
    total_in = total_out = 0
    limits = turn.limits
    text = ""
    for index in range(limits.max_tool_rounds + 1):
        final = index == limits.max_tool_rounds
        if final:
            items.append(llm_tools.text_item("system", ROUND_CAP_NOTE))
        text = ""
        calls: list[ToolCall] = []
        usage_in = usage_out = 0
        stream = llm_tools.stream_with_tools(
            items,
            [] if final else specs,
            purpose=turn.purpose,
            model=turn.model,
            prompt_version=turn.prompt_version,
        )
        async for event in stream:
            if isinstance(event, TextDelta):
                text += event.text
                yield event
            elif isinstance(event, ToolCall):
                calls.append(event)
                yield event
            elif isinstance(event, StreamEnd):
                usage_in = event.usage.input_tokens or 0
                usage_out = event.usage.output_tokens or 0
        total_in += usage_in
        total_out += usage_out

        results: list[ToolResultEvent] = []
        for n, call in enumerate(calls):
            if n >= limits.max_calls_per_round:
                outcome = ToolOutcome(False, error="Too many tool calls in one round; not run.")
            elif call.arguments_error:
                outcome = ToolOutcome(False, error=f"Bad arguments: {call.arguments_error}")
            else:
                outcome = await toolbox.run(call.name, call.arguments)
            result = ToolResultEvent(call, outcome)
            results.append(result)
            yield result
        yield RoundDone(index, text, calls, results, usage_in, usage_out)

        if text:
            items.append(llm_tools.text_item("assistant", text))
        for result in results:
            items.append(llm_tools.tool_call_item(result.call))
            items.append(
                llm_tools.tool_result_item(result.call.call_id, result_json(result.outcome))
            )

        if not calls:
            reason: StopReason = "round_cap" if final else "done"
            yield TurnDone(reason, text, total_in, total_out, index + 1)
            return
        if total_in + total_out > limits.max_turn_tokens:
            yield TextDelta(TOKEN_CAP_TEXT)
            yield RoundDone(index + 1, TOKEN_CAP_TEXT, [], [], 0, 0)
            yield TurnDone("token_cap", TOKEN_CAP_TEXT, total_in, total_out, index + 1)
            return
    # Unreachable: the final round offers no tools, so it has no calls.
    yield TurnDone("round_cap", text, total_in, total_out, limits.max_tool_rounds + 1)


def history_items(messages: Sequence[Any]) -> list[Item]:
    """Stored messages (``role``, ``content``, ``tool_calls``, ``tool_results``) as model items.

    A tool call whose result is missing (a turn cut off mid-round) is dropped,
    because the model API rejects a call with no output.
    """
    results: dict[str, str] = {}
    for message in messages:
        for r in message.tool_results or []:
            results[str(r["call_id"])] = json.dumps(
                {k: v for k, v in r.items() if k in ("ok", "result", "error")}, default=str
            )
    items: list[Item] = []
    for message in messages:
        if message.role == "user":
            items.append(llm_tools.text_item("user", message.content))
        elif message.role == "assistant":
            if message.content:
                items.append(llm_tools.text_item("assistant", message.content))
            for c in message.tool_calls or []:
                call_id = str(c["call_id"])
                if call_id not in results:
                    continue
                items.append(
                    {
                        "type": "tool_call",
                        "call_id": call_id,
                        "name": str(c["name"]),
                        "arguments": json.dumps(c.get("arguments") or {}),
                    }
                )
                items.append(
                    {"type": "tool_result", "call_id": call_id, "output": results[call_id]}
                )
    return items
