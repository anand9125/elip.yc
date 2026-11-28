"""The OpenAI provider, against a mocked HTTP transport (no key, no network)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import JudgeVerdict
from app.llm import gateway
from app.llm.errors import LlmConfigError, LlmError
from app.llm.providers.base import ChatRequest
from app.llm.providers.openai_provider import OpenAIProvider
from tests.llm.helpers import llm_calls

USAGE = {
    "input_tokens": 120,
    "output_tokens": 30,
    "total_tokens": 150,
    "input_tokens_details": {"cached_tokens": 20},
    "output_tokens_details": {"reasoning_tokens": 0},
}


def response_body(
    text: str, *, status: str = "completed", model: str = "gpt-6.2-sol"
) -> dict[str, Any]:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1795860000,
        "model": model,
        "status": status,
        "output": [
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "usage": USAGE,
        "incomplete_details": {"reason": "max_output_tokens"} if status == "incomplete" else None,
    }


class MockOpenAI:
    def __init__(self, reply: Callable[[int, dict[str, Any]], httpx2.Response]) -> None:
        self.reply = reply
        self.bodies: list[dict[str, Any]] = []
        self.headers: list[httpx2.Headers] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/responses"
        body = json.loads(request.content)
        self.bodies.append(body)
        self.headers.append(request.headers)
        return self.reply(len(self.bodies), body)

    def provider(self) -> OpenAIProvider:
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(self.handle))
        return OpenAIProvider("sk-test-not-real", http_client=client)


def request(**overrides: Any) -> ChatRequest:
    base: dict[str, Any] = {
        "model": "gpt-6.2-sol",
        "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hi"}],
        "purpose": "test",
        "timeout": 5.0,
    }
    base.update(overrides)
    return ChatRequest(**base)


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr("app.llm.gateway.asyncio.sleep", fake_sleep)


def test_missing_key_is_a_clear_configuration_error() -> None:
    with pytest.raises(LlmConfigError, match="OPENAI_API_KEY is not set"):
        OpenAIProvider(None)


async def test_complete_sends_the_messages_and_reads_text_and_usage() -> None:
    server = MockOpenAI(lambda call, body: httpx2.Response(200, json=response_body("Hello there.")))
    completion = await server.provider().complete(
        request(max_output_tokens=200, reasoning_effort="low")
    )

    assert completion.text == "Hello there."
    assert completion.model == "gpt-6.2-sol"
    assert (completion.usage.input_tokens, completion.usage.output_tokens) == (120, 30)
    assert completion.usage.cached_input_tokens == 20

    body = server.bodies[0]
    assert body["model"] == "gpt-6.2-sol"
    assert body["input"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Hi"},
    ]
    assert body["store"] is False
    assert body["max_output_tokens"] == 200
    assert body["reasoning"] == {"effort": "low"}
    assert "temperature" not in body and "text" not in body  # only sent when asked for
    assert server.headers[0]["authorization"] == "Bearer sk-test-not-real"


async def test_structured_request_carries_a_strict_schema() -> None:
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}},
              "required": ["ok"], "additionalProperties": False}  # fmt: skip
    server = MockOpenAI(lambda call, body: httpx2.Response(200, json=response_body('{"ok": true}')))
    completion = await server.provider().complete(request(schema_name="Check", json_schema=schema))
    assert completion.text == '{"ok": true}'
    assert server.bodies[0]["text"] == {
        "format": {"type": "json_schema", "name": "Check", "schema": schema, "strict": True}
    }


@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (500, True), (503, True), (400, False), (401, False)]
)
async def test_errors_are_marked_retryable_or_not(status: int, retryable: bool) -> None:
    server = MockOpenAI(
        lambda call, body: httpx2.Response(status, json={"error": {"message": "nope", "type": "x"}})
    )
    with pytest.raises(LlmError) as caught:
        await server.provider().complete(request())
    assert caught.value.retryable is retryable
    assert str(status) in str(caught.value)
    assert len(server.bodies) == 1  # the SDK's own retries are off; the gateway retries


async def test_incomplete_response_is_an_error() -> None:
    server = MockOpenAI(
        lambda c, b: httpx2.Response(200, json=response_body("cut of", status="incomplete"))
    )
    with pytest.raises(LlmError, match="max_output_tokens"):
        await server.provider().complete(request())


async def test_stream_yields_text_then_usage() -> None:
    events = [
        {"type": "response.created", "sequence_number": 0, "response": response_body("", status="in_progress")},
        {"type": "response.output_text.delta", "sequence_number": 1, "item_id": "msg_1",
         "output_index": 0, "content_index": 0, "delta": "Three ", "logprobs": []},
        {"type": "response.output_text.delta", "sequence_number": 2, "item_id": "msg_1",
         "output_index": 0, "content_index": 0, "delta": "roles fit.", "logprobs": []},
        {"type": "response.completed", "sequence_number": 3, "response": response_body("Three roles fit.")},
    ]  # fmt: skip
    sse = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    server = MockOpenAI(
        lambda call, body: httpx2.Response(
            200, content=sse, headers={"content-type": "text/event-stream"}
        )
    )
    chunks = [chunk async for chunk in server.provider().stream(request())]
    assert [c.text for c in chunks if c.text] == ["Three ", "roles fit."]
    assert chunks[-1].usage is not None and chunks[-1].usage.output_tokens == 30
    assert server.bodies[0]["stream"] is True


async def test_gateway_retries_a_429_from_openai_and_records_the_cost(
    db: AsyncSession, no_sleep: None
) -> None:
    def reply(call: int, body: dict[str, Any]) -> httpx2.Response:
        if call < 3:
            return httpx2.Response(
                429, json={"error": {"message": "Rate limit reached", "type": "rate_limit"}}
            )
        return httpx2.Response(200, json=response_body("Done."))

    server = MockOpenAI(reply)
    gateway.set_chat_provider(server.provider())
    assert await llm.chat([{"role": "user", "content": "Hi"}], purpose="test.openai") == "Done."
    assert len(server.bodies) == 3

    row = (await llm_calls(db))[0]
    assert (row.provider, row.model, row.status, row.attempts) == ("openai", "gpt-6.2-sol", "ok", 3)
    assert (row.input_tokens, row.output_tokens, row.cached_input_tokens) == (120, 30, 20)
    # 100 fresh input at $2, 20 cached at $0.10, 30 output at $10, per million tokens.
    assert float(row.cost_usd or 0) == pytest.approx(0.000502)


async def test_gateway_structured_through_openai(db: AsyncSession) -> None:
    verdict = {"status": "kept", "label": "fit", "headline_reason": "Relevant backend work",
               "reasons": ["Built APIs"], "gaps": [], "to_check": [], "appeal": None,
               "ruled_out_reason": None}  # fmt: skip
    server = MockOpenAI(
        lambda call, body: httpx2.Response(200, json=response_body(json.dumps(verdict)))
    )
    gateway.set_chat_provider(server.provider())
    result = await llm.structured(
        [{"role": "user", "content": "Judge this pair."}],
        JudgeVerdict,
        purpose="match.judge",
        model="fast",
    )
    assert result.label == "fit" and result.reasons == ["Built APIs"]

    sent = server.bodies[0]
    assert sent["model"] == "gpt-6-luna"
    fmt = sent["text"]["format"]
    assert fmt["name"] == "JudgeVerdict" and fmt["strict"] is True
    assert fmt["schema"]["additionalProperties"] is False
    assert set(fmt["schema"]["required"]) == set(JudgeVerdict.model_fields)
