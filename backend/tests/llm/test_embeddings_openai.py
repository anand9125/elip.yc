"""The OpenAI embedding backend (A17, B30): no prefix, 768 dims, priced from reported tokens."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from app.core.config import Settings
from app.llm.embeddings import Embedder, OpenAIEmbeddingBackend
from app.llm.fake import fake_embedding
from app.llm.pricing import cost_usd
from app.llm.types import EmbedKind, EmbedLane, Usage


class StubEmbeddings:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        texts = kwargs["input"]
        data = [SimpleNamespace(index=i, embedding=fake_embedding(t)) for i, t in enumerate(texts)]
        return SimpleNamespace(data=data, usage=SimpleNamespace(prompt_tokens=10 * len(texts)))


def _embedder(**overrides: object) -> tuple[Embedder, StubEmbeddings]:
    stub = StubEmbeddings()
    backend = OpenAIEmbeddingBackend(
        None, model="text-embedding-3-small", dim=768, client=SimpleNamespace(embeddings=stub)
    )
    settings = Settings(
        _env_file=None, embedding_bulk_window_ms=1, embedding_interactive_window_ms=1, **overrides
    )  # type: ignore[call-arg, arg-type]
    return Embedder(backend, settings), stub


async def test_no_prefix_on_queries_or_documents_and_dimensions_sent() -> None:
    emb, stub = _embedder()
    await emb.embed(["Staff engineer"], EmbedKind.DOCUMENT, EmbedLane.BULK)
    out = await emb.embed(["remote python"], EmbedKind.QUERY, EmbedLane.INTERACTIVE)
    assert [c["input"] for c in stub.calls] == [["Staff engineer"], ["remote python"]]
    assert all(
        c["dimensions"] == 768 and c["model"] == "text-embedding-3-small" for c in stub.calls
    )
    assert out.tokens == 10 and emb.backend.model == "openai/text-embedding-3-small"


async def test_batches_use_the_openai_batch_size_and_tokens_add_up() -> None:
    emb, stub = _embedder(embedding_openai_batch_size=4)
    out = await emb.embed([f"job {n}" for n in range(10)], EmbedKind.DOCUMENT, EmbedLane.BULK)
    assert [len(c["input"]) for c in stub.calls] == [4, 4, 2]
    assert out.tokens == 100


def test_embedding_price_is_two_cents_per_million_tokens() -> None:
    assert cost_usd("openai/text-embedding-3-small", Usage(input_tokens=7_000_000)) == Decimal(
        "0.140000"
    )
