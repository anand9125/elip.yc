"""chat, chat_stream and structured, against the fake provider."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import JudgeVerdict
from app.llm import gateway
from app.llm.errors import LlmError, StructuredOutputError
from app.llm.fake import example_instance
from app.llm.providers.base import ChatRequest, StreamChunk
from app.llm.types import Completion, Message, Usage
from tests.llm.helpers import llm_calls

MESSAGES: list[Message] = [
    {"role": "system", "content": "You are a recruiter."},
    {"role": "user", "content": "Does this job fit Asha?"},
]


class Extracted(BaseModel):
    title: str
    years: int = Field(ge=0)
    skills: list[str]
    remote: bool
    note: str | None = None


# --- chat ----------------------------------------------------------------------


async def test_chat_is_deterministic_and_recorded(db: AsyncSession) -> None:
    first = await llm.chat(MESSAGES, purpose="test.chat", prompt_version="v3")
    second = await llm.chat(MESSAGES, purpose="test.chat", prompt_version="v3")
    other = await llm.chat([{"role": "user", "content": "Something else"}], purpose="test.chat")
    assert first == second
    assert first != other
    assert first.startswith("[fake:test.chat]")

    rows = await llm_calls(db)
    assert len(rows) == 3  # one row per call
    row = rows[0]
    assert (row.kind, row.purpose, row.provider, row.status) == ("chat", "test.chat", "fake", "ok")
    assert row.model == "gpt-6.2-sol"  # the configured "smart" model
    assert row.prompt_version == "v3"
    assert row.input_tokens and row.output_tokens
    assert row.latency_ms >= 0 and row.attempts == 1
    assert len(row.request_hash) == 64
    assert rows[0].request_hash == rows[1].request_hash != rows[2].request_hash


async def test_chat_model_tiers_and_explicit_names(db: AsyncSession) -> None:
    await llm.chat(MESSAGES, purpose="t", model="fast")
    await llm.chat(MESSAGES, purpose="t", model=llm.ModelTier.SMART)
    await llm.chat(MESSAGES, purpose="t", model="gpt-6.2-astra")
    assert [row.model for row in await llm_calls(db)] == [
        "gpt-6-luna",
        "gpt-6.2-sol",
        "gpt-6.2-astra",
    ]
    assert llm.resolve_model("fast") == "gpt-6-luna"


async def test_chat_canned_reply(db: AsyncSession) -> None:
    llm.fake_llm.on_chat("agent.reply", "Understood: no fintech.")
    llm.fake_llm.on_chat("agent.echo", lambda messages: messages[-1]["content"].upper())
    assert await llm.chat(MESSAGES, purpose="agent.reply") == "Understood: no fintech."
    assert await llm.chat(MESSAGES, purpose="agent.echo") == "DOES THIS JOB FIT ASHA?"


async def test_chat_stream_yields_the_same_text_in_pieces(db: AsyncSession) -> None:
    llm.fake_llm.on_chat("agent.reply", "Here are three roles that fit you.")
    pieces = [piece async for piece in llm.chat_stream(MESSAGES, purpose="agent.reply")]
    assert len(pieces) > 1
    assert "".join(pieces) == "Here are three roles that fit you."

    rows = await llm_calls(db)
    assert len(rows) == 1
    assert rows[0].meta == {"stream": True}
    assert rows[0].status == "ok" and rows[0].output_tokens


class FlakyProvider:
    """Fails with a retryable error a set number of times, then answers."""

    name = "flaky"

    def __init__(self, failures: int, *, retryable: bool = True) -> None:
        self.failures = failures
        self.retryable = retryable
        self.calls = 0

    async def complete(self, request: ChatRequest) -> Completion:
        self.calls += 1
        if self.calls <= self.failures:
            raise LlmError("OpenAI 429: rate limited", retryable=self.retryable)
        return Completion(text="ok", model=request.model, usage=Usage(1000, 500, 200))

    async def stream(self, request: ChatRequest) -> AsyncIterator[StreamChunk]:
        self.calls += 1
        if self.calls <= self.failures:
            raise LlmError("OpenAI 503", retryable=self.retryable)
        yield StreamChunk(text="ok")
        yield StreamChunk(usage=Usage(10, 1, 0), model=request.model)


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    monkeypatch.setattr("app.llm.gateway.asyncio.sleep", fake_sleep)
    return delays


async def test_chat_retries_transient_failures_with_backoff(
    db: AsyncSession, no_sleep: list[float]
) -> None:
    provider = FlakyProvider(failures=2)
    gateway.set_chat_provider(provider)
    assert await llm.chat(MESSAGES, purpose="t") == "ok"
    assert provider.calls == 3
    assert len(no_sleep) == 2 and no_sleep[0] < no_sleep[1] * 2  # jittered, growing
    assert all(delay > 0 for delay in no_sleep)

    row = (await llm_calls(db))[0]
    assert row.attempts == 3 and row.status == "ok" and row.provider == "flaky"
    # 800 fresh input at $2, 200 cached at $0.10, 500 output at $10, per million.
    assert float(row.cost_usd or 0) == pytest.approx(0.00662)
    assert row.cached_input_tokens == 200


async def test_chat_gives_up_after_the_retries(db: AsyncSession, no_sleep: list[float]) -> None:
    provider = FlakyProvider(failures=99)
    gateway.set_chat_provider(provider)
    with pytest.raises(LlmError):
        await llm.chat(MESSAGES, purpose="t")
    assert provider.calls == 4  # the first try and LLM_MAX_RETRIES (3) retries

    row = (await llm_calls(db))[0]
    assert row.status == "error" and row.attempts == 4 and "429" in (row.error or "")


async def test_chat_does_not_retry_permanent_failures(
    db: AsyncSession, no_sleep: list[float]
) -> None:
    provider = FlakyProvider(failures=99, retryable=False)
    gateway.set_chat_provider(provider)
    with pytest.raises(LlmError):
        await llm.chat(MESSAGES, purpose="t")
    assert provider.calls == 1 and no_sleep == []


async def test_stream_retries_before_the_first_piece(
    db: AsyncSession, no_sleep: list[float]
) -> None:
    provider = FlakyProvider(failures=1)
    gateway.set_chat_provider(provider)
    assert [p async for p in llm.chat_stream(MESSAGES, purpose="t")] == ["ok"]
    row = (await llm_calls(db))[0]
    assert row.attempts == 2 and row.status == "ok" and row.input_tokens == 10


# --- structured output ---------------------------------------------------------


async def test_structured_default_reply_is_a_valid_instance(db: AsyncSession) -> None:
    result = await llm.structured(MESSAGES, Extracted, purpose="test.extract", prompt_version="v1")
    assert isinstance(result, Extracted)
    assert result == await llm.structured(MESSAGES, Extracted, purpose="test.extract")

    row = (await llm_calls(db))[0]
    assert (row.kind, row.status, row.prompt_version) == ("structured", "ok", "v1")
    assert row.meta == {"schema": "Extracted", "repaired": False}

    request = llm.fake_llm.requests[0]
    assert request.schema_name == "Extracted"
    assert request.json_schema is not None
    assert request.json_schema["additionalProperties"] is False
    assert request.json_schema["required"] == ["title", "years", "skills", "remote", "note"]


async def test_structured_canned_reply(db: AsyncSession) -> None:
    verdict = JudgeVerdict(
        status="kept", label="strong_fit", headline_reason="Six years of payments work",
        reasons=["Built a settlement system"], gaps=["No Kafka"], to_check=["Salary not listed"],
    )  # fmt: skip
    llm.fake_llm.on_structured("match.judge", verdict)
    assert await llm.structured(MESSAGES, JudgeVerdict, purpose="match.judge") == verdict

    llm.fake_llm.on_structured(
        "match.judge.dict",
        {"status": "ruled_out", "headline_reason": "Fintech", "ruled_out_reason": "No fintech."},
    )
    ruled_out = await llm.structured(MESSAGES, JudgeVerdict, purpose="match.judge.dict")
    assert ruled_out.status == "ruled_out" and ruled_out.label is None


async def test_structured_repairs_an_invalid_reply_once(db: AsyncSession) -> None:
    replies = [
        # Breaks JudgeVerdict's own rule: kept without a label.
        {"status": "kept", "headline_reason": "Looks good"},
        {"status": "kept", "label": "fit", "headline_reason": "Looks good"},
    ]
    seen: list[list[Message]] = []

    def reply(messages: list[Message]) -> dict[str, object]:
        seen.append(messages)
        return replies[len(seen) - 1]

    llm.fake_llm.on_structured("match.judge", reply)
    verdict = await llm.structured(MESSAGES, JudgeVerdict, purpose="match.judge")
    assert verdict.label == "fit"

    # The repair request shows the model its output and what was wrong with it.
    assert len(seen) == 2
    assert seen[1][:2] == MESSAGES
    assert seen[1][2]["role"] == "assistant" and "Looks good" in seen[1][2]["content"]
    assert "needs a label" in seen[1][3]["content"]

    rows = await llm_calls(db)
    assert len(rows) == 1  # one call, one row, both attempts in it
    assert rows[0].attempts == 2 and rows[0].status == "ok"
    assert rows[0].meta == {"schema": "JudgeVerdict", "repaired": True}


async def test_structured_fails_when_the_repair_is_also_invalid(db: AsyncSession) -> None:
    llm.fake_llm.on_structured("match.judge", {"status": "kept", "headline_reason": "x"})
    with pytest.raises(StructuredOutputError, match="after one repair"):
        await llm.structured(MESSAGES, JudgeVerdict, purpose="match.judge")
    assert len(llm.fake_llm.requests) == 2  # exactly one repair, no more

    row = (await llm_calls(db))[0]
    assert row.status == "error" and row.attempts == 2 and row.meta["repaired"] is True


async def test_structured_handles_non_json_text(db: AsyncSession) -> None:
    class Text:
        name = "text"
        calls = 0

        async def complete(self, request: ChatRequest) -> Completion:
            Text.calls += 1
            text = (
                "Sure! Here you go."
                if Text.calls == 1
                else '{"title":"SWE","years":2,"skills":[],"remote":true,"note":null}'
            )
            return Completion(text=text, model=request.model)

        def stream(self, request: ChatRequest) -> AsyncIterator[StreamChunk]:
            raise NotImplementedError

    gateway.set_chat_provider(Text())
    result = await llm.structured(MESSAGES, Extracted, purpose="t")
    assert result.title == "SWE" and Text.calls == 2


def test_default_fake_reply_explains_itself_when_it_cannot_guess() -> None:
    with pytest.raises(ValueError, match="on_structured"):
        example_instance(JudgeVerdict)  # needs a label when kept: register a reply instead
    assert example_instance(Extracted).years == 0


async def test_a_failed_log_write_does_not_fail_the_call(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise RuntimeError("database is down")

    monkeypatch.setattr("app.llm.recorder.session_scope", broken)
    assert (await llm.chat(MESSAGES, purpose="t")).startswith("[fake:t]")
    assert "could not record llm call" in caplog.text
