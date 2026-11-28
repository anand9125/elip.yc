"""Connectors: real board responses parse into RawPosting; HTTP failures are handled."""

from __future__ import annotations

import httpx
import pytest

from app.contracts import JobSourceKind
from app.jobs.cleanup import html_to_text, parse_timestamp, split_locations
from app.jobs.connectors import (
    USER_AGENT,
    AshbyConnector,
    BoardNotFoundError,
    GreenhouseConnector,
    LeverConnector,
    ashby,
    greenhouse,
    lever,
)
from tests.jobs.helpers import board_fixture


def test_greenhouse_parse() -> None:
    postings = greenhouse.parse("monzo", board_fixture("greenhouse-monzo.json"))
    assert len(postings) == 3
    first = postings[0]
    assert first.source == JobSourceKind.GREENHOUSE
    assert first.board_token == "monzo"
    assert first.external_id.isdigit()
    assert first.title == "Android Engineer"
    assert "<" not in first.description and len(first.description) > 500
    assert first.url and first.url.startswith("https://")
    assert first.locations
    assert first.posted_at is not None and first.posted_at.tzinfo is not None


def test_lever_parse_reads_workplace_and_lists() -> None:
    postings = lever.parse("cred", board_fixture("lever-cred.json"))
    assert len(postings) == 3
    assert {p.workplace for p in postings} == {"onsite"}
    assert all(p.description for p in postings)
    assert all(p.locations for p in postings)


def test_ashby_parse_reads_workplace() -> None:
    postings = ashby.parse("linear", board_fixture("ashby-linear.json"))
    assert [p.workplace for p in postings] == ["remote", "remote", "remote"]
    assert all(len(p.description) > 200 for p in postings)


def test_ashby_skips_unlisted_and_reads_yearly_pay() -> None:
    data = {
        "jobs": [
            {"id": "a", "title": "Hidden", "isListed": False, "descriptionHtml": "<p>x</p>"},
            {
                "id": "b",
                "title": "Engineer",
                "descriptionHtml": "<p>Build things</p>",
                "location": "London",
                "secondaryLocations": [{"location": "Paris"}, {"location": "London"}],
                "compensation": {
                    "summaryComponents": [
                        {"compensationType": "Equity", "minValue": 1, "maxValue": 2},
                        {
                            "compensationType": "Salary",
                            "minValue": 90000,
                            "maxValue": 120000,
                            "currencyCode": "GBP",
                            "interval": "1 YEAR",
                        },
                    ]
                },
            },
        ]
    }
    [only] = ashby.parse("acme", data)
    assert only.external_id == "b"
    assert only.locations == ["London", "Paris"]
    assert only.pay is not None and (only.pay.min, only.pay.max, only.pay.currency) == (
        90000,
        120000,
        "GBP",
    )


def test_lever_pay_monthly_becomes_yearly_and_hourly_is_dropped() -> None:
    base = {"id": "1", "text": "Analyst", "descriptionPlain": "Analyse", "categories": {}}
    monthly = lever.parse(
        "x",
        [
            {
                **base,
                "salaryRange": {
                    "min": 1000,
                    "max": 2000,
                    "currency": "eur",
                    "interval": "per-month-salary",
                },
            }
        ],
    )
    hourly = lever.parse(
        "x",
        [
            {
                **base,
                "salaryRange": {
                    "min": 20,
                    "max": 30,
                    "currency": "USD",
                    "interval": "per-hour-wage",
                },
            }
        ],
    )
    assert monthly[0].pay is not None and (
        monthly[0].pay.min,
        monthly[0].pay.max,
        monthly[0].pay.currency,
    ) == (12000, 24000, "EUR")
    assert hourly[0].pay is None


def test_greenhouse_pay_ranges_are_cents() -> None:
    data = {"jobs": [{"id": 1, "title": "SRE", "content": "&lt;p&gt;Run things&lt;/p&gt;",
                      "pay_input_ranges": [{"min_cents": 15000000, "max_cents": 20000000, "currency_type": "USD"}]}]}  # fmt: skip
    [p] = greenhouse.parse("acme", data)
    assert p.description == "Run things"
    assert p.pay is not None and (p.pay.min, p.pay.max) == (150000, 200000)


def test_html_to_text_keeps_structure() -> None:
    text = html_to_text(
        "<h2>Role</h2><p>Build <b>fast</b> APIs.<br>Ship.</p><ul><li>Go</li><li>SQL</li></ul><script>x()</script>"
    )
    assert text.splitlines() == ["Role", "Build fast APIs.", "Ship.", "- Go", "- SQL"]
    assert html_to_text(None) == ""
    # Greenhouse escapes its HTML.
    assert html_to_text("&lt;p&gt;Hello &amp;amp; bye&lt;/p&gt;") == "Hello & bye"


def test_small_helpers() -> None:
    assert split_locations("London; Remote - UK | Paris") == ["London", "Remote - UK", "Paris"]
    assert split_locations(None) == []
    assert parse_timestamp(1_700_000_000_000) is not None
    assert parse_timestamp("2026-01-02T03:04:05Z") is not None
    assert parse_timestamp("not a date") is None


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler, headers={"User-Agent": USER_AGENT})


async def test_404_is_board_not_found() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    async with _client(transport) as client:
        with pytest.raises(BoardNotFoundError):
            await LeverConnector(client).fetch("nope")


async def test_retries_on_5xx_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.jobs.connectors.base.asyncio.sleep", _no_sleep)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        if len(seen) < 3:
            return httpx.Response(503)
        return httpx.Response(200, json=board_fixture("ashby-linear.json"))

    async with _client(httpx.MockTransport(handler)) as client:
        postings = await AshbyConnector(client).fetch("linear")
    assert len(postings) == 3
    assert len(seen) == 3
    assert seen[0] == USER_AGENT


async def test_gives_up_after_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.jobs.connectors.base.asyncio.sleep", _no_sleep)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow", request=request)

    async with _client(httpx.MockTransport(handler)) as client:
        connector = GreenhouseConnector(client)
        with pytest.raises(httpx.ConnectTimeout):
            await connector.fetch("acme")


async def _no_sleep(_: float) -> None:
    return None
