"""Prices in US dollars per one million tokens (OpenAI standard tier).

Read from https://developers.openai.com/api/docs/pricing on 2026-11-28. The
cached-input price for the two models marked "derived" is not in the standard
table on that page; it is taken as twice the published Flex cached price,
because Flex is half of standard for every published pair.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.llm.types import Usage

MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    input: Decimal
    output: Decimal
    cached_input: Decimal


PRICES: dict[str, Price] = {
    "gpt-6.2-astra": Price(Decimal("8.00"), Decimal("40.00"), Decimal("0.40")),
    "gpt-6.2-sol": Price(Decimal("2.00"), Decimal("10.00"), Decimal("0.10")),
    "gpt-6-astra": Price(Decimal("10.00"), Decimal("50.00"), Decimal("1.00")),
    "gpt-6.1-sol": Price(Decimal("2.00"), Decimal("10.00"), Decimal("0.10")),
    "gpt-6.1-terra": Price(Decimal("1.00"), Decimal("5.00"), Decimal("0.05")),  # derived
    "gpt-6-luna": Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.01")),  # derived
    # Embeddings: $0.02 per 1M input tokens, read from
    # https://developers.openai.com/api/docs/models/text-embedding-3-small on 2026-11-28.
    # Keyed by the stored model stamp; priced from the tokens OpenAI reports.
    "openai/text-embedding-3-small": Price(Decimal("0.02"), Decimal("0"), Decimal("0.02")),
}


def cost_usd(model: str, usage: Usage) -> Decimal | None:
    """The cost of one call, or None when the model has no known price.

    Self-hosted embeddings and the fake provider cost nothing per call, so
    they also return None rather than a made-up zero.
    """
    price = PRICES.get(model)
    if price is None or usage.input_tokens is None:
        return None
    cached = min(usage.cached_input_tokens or 0, usage.input_tokens)
    fresh = usage.input_tokens - cached
    total = (
        Decimal(fresh) * price.input
        + Decimal(cached) * price.cached_input
        + Decimal(usage.output_tokens or 0) * price.output
    ) / MILLION
    return total.quantize(Decimal("0.000001"))
