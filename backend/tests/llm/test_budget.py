"""The hard budget (A18, B31): a ledger at the limit refuses real calls."""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal

import psycopg
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.core.config import get_settings
from app.llm import budget, gateway
from app.llm.budget import BudgetExceededError
from app.llm.fake import FakeChatProvider


class PaidFake(FakeChatProvider):
    """The fake's replies under a real provider's name, so the guard applies."""

    name = "openai"


@pytest.fixture
async def ledger(db: AsyncSession) -> AsyncIterator[None]:  # db: llm_calls rows are cleaned up
    settings = get_settings()
    await budget.total()  # creates the test ledger
    dsn = settings._dsn("postgresql", budget.ledger_database(settings))
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("TRUNCATE spend")
    yield
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("TRUNCATE spend")


async def test_ledger_at_the_limit_refuses_and_below_it_records(
    ledger: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "llm_hard_budget_usd", 1.0)
    paid = PaidFake()
    paid.on_chat("t.paid", "hello")
    gateway.set_chat_provider(paid)
    try:
        assert await llm.chat([{"role": "user", "content": "hi"}], purpose="t.paid") == "hello"
        await budget.add("openai", "t.manual", "m", Decimal("0.99"))
        assert Decimal("0.99") < await budget.total() < Decimal(1)  # the call was recorded too
        await llm.chat([{"role": "user", "content": "hi again"}], purpose="t.paid")
        await budget.add("openai", "t.manual", "m", Decimal("0.5"))
        with pytest.raises(BudgetExceededError, match="hard budget"):
            await llm.chat([{"role": "user", "content": "one more"}], purpose="t.paid")
        assert "TOTAL" in await budget.report()
    finally:
        gateway.set_chat_provider(None)


async def test_the_fake_provider_never_touches_the_ledger(
    ledger: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "llm_hard_budget_usd", 0.0)  # would refuse anything paid
    assert await llm.chat([{"role": "user", "content": "hi"}], purpose="t.fake")
    await llm.embed(["x"], kind="document", lane="bulk")
    assert await budget.total() == 0


async def test_an_unreachable_ledger_fails_closed(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "db_port", 1)
    budget._ready.clear()
    with pytest.raises(BudgetExceededError, match="fails closed"):
        await budget.check("openai", "t.down")
