"""The response cache."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.llm import cache, gateway
from app.llm.models import LlmCacheEntry
from app.llm.types import Message
from tests.llm.helpers import llm_calls

MESSAGES: list[Message] = [{"role": "user", "content": "hello"}]


class Answer(BaseModel):
    text: str


@pytest.fixture
def cache_on() -> Iterator[None]:
    cache.set_enabled(True)
    yield
    cache.set_enabled(None)


def test_off_in_tests_by_default() -> None:
    assert cache.is_enabled() is False


async def test_repeated_chat_makes_one_provider_call(db: AsyncSession, cache_on: None) -> None:
    gateway.fake_llm.on_chat("t.chat", "hi there")
    first = await llm.chat(MESSAGES, purpose="t.chat")
    second = await llm.chat(MESSAGES, purpose="t.chat")
    assert first == second == "hi there"
    assert len(gateway.fake_llm.requests) == 1
    rows = await llm_calls(db)
    assert len(rows) == 2
    assert rows[0].meta.get("cached") is None and rows[0].cost_usd and rows[0].cost_usd > 0
    assert rows[1].meta["cached"] is True
    assert rows[1].cost_usd == Decimal(0)
    assert rows[1].attempts == 0
    assert rows[1].request_hash == rows[0].request_hash
    assert rows[1].meta["original_input_tokens"] == rows[0].input_tokens
    entry = await db.scalar(select(LlmCacheEntry))
    assert entry is not None and entry.hits == 1


async def test_structured_is_cached_and_revalidated(db: AsyncSession, cache_on: None) -> None:
    gateway.fake_llm.on_structured("t.s", {"text": "ok"})
    a = await llm.structured(MESSAGES, Answer, purpose="t.s")
    b = await llm.structured(MESSAGES, Answer, purpose="t.s")
    assert a == b == Answer(text="ok")
    assert len(gateway.fake_llm.requests) == 1


async def test_prompt_version_is_part_of_the_key(db: AsyncSession, cache_on: None) -> None:
    await llm.chat(MESSAGES, purpose="t.v", prompt_version="p.v1")
    await llm.chat(MESSAGES, purpose="t.v", prompt_version="p.v2")
    assert len(gateway.fake_llm.requests) == 2


async def test_bypass_skips_read_and_write(db: AsyncSession, cache_on: None) -> None:
    await llm.chat(MESSAGES, purpose="t.b")
    with cache.bypass():
        await llm.chat(MESSAGES, purpose="t.b")
    assert len(gateway.fake_llm.requests) == 2
    rows = await llm_calls(db)
    assert not any(r.meta.get("cached") for r in rows)


async def test_off_means_no_cache(db: AsyncSession) -> None:
    await llm.chat(MESSAGES, purpose="t.off")
    await llm.chat(MESSAGES, purpose="t.off")
    assert len(gateway.fake_llm.requests) == 2
    assert await db.scalar(select(LlmCacheEntry)) is None


async def test_failed_calls_are_not_cached(db: AsyncSession, cache_on: None) -> None:
    gateway.fake_llm.on_structured("t.bad", {"wrong": 1})
    with pytest.raises(llm.StructuredOutputError):
        await llm.structured(MESSAGES, Answer, purpose="t.bad")
    assert await db.scalar(select(LlmCacheEntry)) is None


async def test_tagged_adds_meta(db: AsyncSession) -> None:
    with llm.tagged(eval_run_id="r1"):
        await llm.chat(MESSAGES, purpose="t.tag")
    await llm.chat(MESSAGES, purpose="t.tag")
    rows = await llm_calls(db)
    assert rows[0].meta["eval_run_id"] == "r1"
    assert "eval_run_id" not in rows[1].meta


@pytest.mark.parametrize(
    "purpose",
    [
        "people.parse_resume",
        "agent.memory.extract",
        "agent.turn",
        "agent.reply",
        "delivery.tailor_resume",
    ],
)
async def test_replies_with_a_persons_data_are_never_cached(
    db: AsyncSession, cache_on: None, purpose: str
) -> None:
    """B34, enforced in the gateway by purpose."""
    await llm.chat(MESSAGES, purpose=purpose)
    await llm.chat(MESSAGES, purpose=purpose)
    assert len(gateway.fake_llm.requests) == 2
    assert await db.scalar(select(LlmCacheEntry)) is None


def test_personal_purposes_match_by_prefix_only() -> None:
    assert cache.is_personal("agent.turn") and cache.is_personal("people.parse_resume")
    assert not cache.is_personal("agentic.x") and not cache.is_personal("jobs.enrich")
    assert cache.is_personal("match.judge") and cache.is_personal("companies.explain")  # L3
    assert not cache.is_personal("jobs.enrich")


async def test_eval_fixture_cases_may_use_the_cache(db: AsyncSession, cache_on: None) -> None:
    with cache.fixture_data():
        await llm.chat(MESSAGES, purpose="agent.memory.extract")
        await llm.chat(MESSAGES, purpose="agent.memory.extract")
    assert len(gateway.fake_llm.requests) == 1
