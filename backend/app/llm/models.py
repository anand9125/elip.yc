"""One row per LLM or embedding call: what it was for, what it cost, how long it took."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import Index, Integer, Numeric, SmallInteger, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.contracts.enums import LlmCallKind, LlmCallStatus
from app.core.db import Base, enum_check


class LlmCall(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (
        enum_check("kind", LlmCallKind),
        enum_check("status", LlmCallStatus),
        Index("ix_llm_calls_purpose_created_at", "purpose", "created_at"),
        Index("ix_llm_calls_request_hash", "request_hash"),
        Index("ix_llm_calls_created_at", "created_at"),
    )

    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    purpose: Mapped[str] = mapped_column(String(100), nullable=False)  # "match.judge"
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # openai, tei, fake
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cached_input_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    # SHA-256 of (kind, model, prompt version, input). Equal hash => same request.
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("1"))
    # Embedding calls: texts, unique texts, batches, characters, lane.
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
