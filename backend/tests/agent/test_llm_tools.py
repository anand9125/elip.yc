"""The gateway's tool-calling stream: events, retries, recording, the guard."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.toolbox import ToolOutcome, specs
from app.llm import tools as llm_tools
from app.llm.errors import LlmConfigError, LlmError
from app.llm.models import LlmCall
from app.llm.tools import StreamEnd, TextDelta, ToolCall, ToolSpec
from tests.agent.helpers import call

SPEC = ToolSpec("get_profile", "the profile", {"type": "object", "properties": {}})


async def collect(**kwargs):  # type: ignore[no-untyped-def]
    items = [llm_tools.text_item("user", "hello")]
    return [e async for e in llm_tools.stream_with_tools(items, [SPEC], **kwargs)]


async def test_text_and_tool_calls_stream_then_one_end(db: AsyncSession) -> None:
    llm_tools.fake_tools.on_round(
        "t.stream", lambda items, specs: ["Let me look.", call("get_profile")]
    )
    events = await collect(purpose="t.stream")
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Let me look."
    assert sum(isinstance(e, TextDelta) for e in events) == 3  # streamed word by word
    calls = [e for e in events if isinstance(e, ToolCall)]
    assert [(c.name, c.arguments) for c in calls] == [("get_profile", {})]
    assert isinstance(events[-1], StreamEnd)
    assert sum(isinstance(e, StreamEnd) for e in events) == 1
    row = (await db.scalars(select(LlmCall).where(LlmCall.purpose == "t.stream"))).one()
    assert row.kind == "chat" and row.status == "ok"
    assert row.meta["stream"] is True
    assert row.meta["tools"] == ["get_profile"]
    assert row.meta["tool_calls"] == 1
    assert row.input_tokens and row.output_tokens


async def test_retryable_failure_before_the_first_event_is_retried(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(llm_tools, "backoff_seconds", lambda attempt: 0)
    llm_tools.fake_tools.fail_next(LlmError("429", retryable=True), times=2)
    events = await collect(purpose="t.retry")
    assert isinstance(events[-1], StreamEnd)
    row = (await db.scalars(select(LlmCall).where(LlmCall.purpose == "t.retry"))).one()
    assert row.attempts == 3 and row.status == "ok"


async def test_non_retryable_failure_is_raised_and_recorded(db: AsyncSession) -> None:
    llm_tools.fake_tools.fail_next(LlmError("400 bad request", retryable=False))
    with pytest.raises(LlmError):
        await collect(purpose="t.fail")
    row = (await db.scalars(select(LlmCall).where(LlmCall.purpose == "t.fail"))).one()
    assert row.status == "error" and "400" in (row.error or "")


def test_bad_json_arguments_are_flagged_not_raised() -> None:
    parsed = ToolCall.parse("c1", "explain_match", "{not json")
    assert parsed.arguments == {} and parsed.arguments_error
    assert ToolCall.parse("c2", "x", "[1]").arguments_error == "arguments must be a JSON object"


def test_real_provider_is_refused_without_the_spending_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_provider", "openai")
    monkeypatch.setattr(llm_tools, "guard_available", lambda: False)
    llm_tools.set_tool_provider(None)
    with pytest.raises(LlmConfigError):
        llm_tools.get_tool_provider()


def test_openai_input_mapping() -> None:
    tool_call = call("get_matches", call_id="abc", status="kept")
    items = [
        llm_tools.text_item("system", "rules"),
        llm_tools.tool_call_item(tool_call),
        llm_tools.tool_result_item("abc", ToolOutcome(True, {"x": 1}).as_json()),
    ]
    mapped = llm_tools.OpenAIToolProvider._input(items)
    assert mapped == [
        {"role": "system", "content": "rules"},
        {
            "type": "function_call",
            "call_id": "abc",
            "name": "get_matches",
            "arguments": '{"status": "kept"}',
        },
        {
            "type": "function_call_output",
            "call_id": "abc",
            "output": '{"ok": true, "result": {"x": 1}}',
        },
    ]


def test_every_tool_spec_is_an_object_schema() -> None:
    names = [s.name for s in specs()]
    assert names == [
        "remember",
        "get_profile",
        "search_jobs",
        "get_matches",
        "explain_match",
        "find_matches",
        "tailor_resume",
        "hide_from_employer",
        "set_visibility",
        "give_feedback",
    ]
    for spec in specs():
        assert spec.parameters["type"] == "object"
        assert spec.description
