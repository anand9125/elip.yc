"""Small pure pieces: pricing, backoff, the strict schema."""

from __future__ import annotations

from decimal import Decimal

from app.contracts import JobData, JudgeVerdict, PreferenceData, ProfileData
from app.core.config import get_settings
from app.llm.pricing import PRICES, cost_usd
from app.llm.retry import backoff_seconds, parse_retry_after
from app.llm.schema import strict_json_schema
from app.llm.types import Usage


def test_cost_uses_fresh_cached_and_output_prices() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000, cached_input_tokens=0)
    assert cost_usd("gpt-6.2-sol", usage) == Decimal("12.000000")
    assert cost_usd("gpt-6-luna", usage) == Decimal("0.600000")
    cached = Usage(input_tokens=1_000_000, output_tokens=0, cached_input_tokens=1_000_000)
    assert cost_usd("gpt-6.2-sol", cached) == Decimal("0.100000")


def test_cost_is_unknown_for_unpriced_models() -> None:
    assert cost_usd("Qwen/Qwen3-Embedding-0.6B", Usage(input_tokens=10)) is None
    assert cost_usd("gpt-6.2-sol", Usage()) is None


def test_the_default_models_have_prices() -> None:
    settings = get_settings()
    assert settings.llm_model_smart in PRICES and settings.llm_model_fast in PRICES


def test_backoff_grows_is_jittered_and_capped() -> None:
    for attempt, ceiling in [(1, 0.5), (2, 1.0), (3, 2.0), (10, 20.0)]:
        samples = [backoff_seconds(attempt) for _ in range(200)]
        assert all(ceiling / 2 <= s <= ceiling for s in samples)
        assert len(set(samples)) > 50  # jitter
    assert backoff_seconds(1, retry_after=7.0) >= 7.0
    assert backoff_seconds(1, retry_after=9999.0) <= 20.0


def test_parse_retry_after() -> None:
    assert parse_retry_after("3") == 3.0
    assert parse_retry_after("0.5") == 0.5
    assert parse_retry_after(None) is None
    assert parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT") is None
    assert parse_retry_after("-1") is None


def _objects(node: object) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    if isinstance(node, dict):
        if "properties" in node:
            found.append(node)
        for value in node.values():
            found.extend(_objects(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_objects(value))
    return found


def test_strict_schema_closes_every_object_and_requires_every_field() -> None:
    for model in (JudgeVerdict, JobData, ProfileData, PreferenceData):
        schema = strict_json_schema(model)
        objects = _objects(schema)
        assert objects, model.__name__
        for obj in objects:
            assert obj["additionalProperties"] is False
            assert obj["required"] == list(obj["properties"].keys())  # type: ignore[union-attr]
        assert "default" not in str(schema.get("properties", {}).get("reasons", {}))


def test_strict_schema_keeps_properties_named_like_keywords() -> None:
    # EducationData has a field called "field"; ProfileData nests it. A property
    # that happens to be named "title" or "default" must survive too.
    from pydantic import BaseModel

    class Tricky(BaseModel):
        title: str
        default: int = 3

    schema = strict_json_schema(Tricky)
    assert set(schema["properties"]) == {"title", "default"}
    assert schema["required"] == ["title", "default"]
    assert "title" not in schema  # the schema-level title keyword is dropped
