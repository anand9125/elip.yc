"""Writes the ``llm_calls`` row for every call (decision B7).

The row is written in its own short transaction, so it survives even when
the caller's transaction rolls back: a failed request still cost money.
A failure to write the row is logged and never fails the call itself.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.contracts.enums import LlmCallKind, LlmCallStatus
from app.core.db import session_scope
from app.llm.models import LlmCall
from app.llm.pricing import cost_usd
from app.llm.types import Usage

logger = logging.getLogger(__name__)


def request_hash(kind: LlmCallKind, model: str, prompt_version: str | None, payload: Any) -> str:
    """SHA-256 of what makes two requests the same request."""
    body = json.dumps(
        {"kind": kind.value, "model": model, "prompt_version": prompt_version, "payload": payload},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


@dataclass
class CallRecord:
    kind: LlmCallKind
    purpose: str
    provider: str
    model: str
    request_hash: str
    prompt_version: str | None = None
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    status: LlmCallStatus = LlmCallStatus.OK
    error: str | None = None
    attempts: int = 1
    meta: dict[str, Any] = field(default_factory=dict)
    cost_usd: Decimal | None = None


async def record_call(record: CallRecord) -> None:
    cost = record.cost_usd if record.cost_usd is not None else cost_usd(record.model, record.usage)
    try:
        async with session_scope() as session:
            session.add(
                LlmCall(
                    kind=record.kind.value,
                    purpose=record.purpose,
                    provider=record.provider,
                    model=record.model,
                    prompt_version=record.prompt_version,
                    input_tokens=record.usage.input_tokens,
                    output_tokens=record.usage.output_tokens,
                    cached_input_tokens=record.usage.cached_input_tokens,
                    cost_usd=cost,
                    latency_ms=record.latency_ms,
                    status=record.status.value,
                    error=record.error[:2000] if record.error else None,
                    request_hash=record.request_hash,
                    attempts=record.attempts,
                    meta=record.meta,
                )
            )
    except Exception:
        logger.exception(
            "could not record llm call",
            extra={"purpose": record.purpose, "kind": record.kind.value},
        )
