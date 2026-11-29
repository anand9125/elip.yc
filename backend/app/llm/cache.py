"""Response cache: the same request (same hash) returns the stored reply.

Off unless ``LLM_CACHE_ENABLED=true``; tests leave it off. It covers
``chat`` and ``structured`` (not ``chat_stream`` and not ``embed``). A hit
still writes an ``llm_calls`` row, with ``meta.cached = true`` and cost 0,
so the cost report shows the hit without counting its money twice.

Replies that carry a person's data (``PERSONAL_PURPOSES``: resume parsing,
memory extraction, agent turns, tailoring) never use it (B34). The eval runner
alone lifts that for its fixture cases with :func:`fixture_data`.

Skip it for one block of calls with :func:`bypass`::

    with llm.cache.bypass():
        await llm.structured(...)          # always goes to the provider

The key is the request hash already on every ``llm_calls`` row: kind,
model, prompt version, messages, temperature, output limit, reasoning
effort and schema. A new prompt version is a new key by construction.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import ENV_FILES, get_settings
from app.core.db import session_scope
from app.llm.models import LlmCacheEntry
from app.llm.types import Usage

logger = logging.getLogger(__name__)


class CacheSettings(BaseSettings):
    """Read from the same files and environment as ``Settings``."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILES, env_file_encoding="utf-8", extra="ignore", env_prefix="LLM_CACHE_"
    )

    enabled: bool = False  # LLM_CACHE_ENABLED
    ttl_days: float | None = None  # LLM_CACHE_TTL_DAYS; None keeps entries forever


# B34: replies to these purposes carry a person's data (their resume, their
# words, their drafts). They are never read from or written to the cache, so a
# cached copy cannot outlive the person's account. A purpose matches an entry
# exactly or as a dotted prefix ("agent" covers "agent.turn").
# L3: the match judge and the company explanations also quote the person's
# profile in their reasons ("Built payment APIs [profile: ...]"), so they are
# personal too. Evals still cache them (their inputs are fixtures).
PERSONAL_PURPOSES = (
    "people.parse_resume",
    "agent",
    "delivery.tailor_resume",
    "match.judge",
    "companies.explain",
)

_override: bool | None = None
_fixture_data: ContextVar[bool] = ContextVar("llm_cache_fixture_data", default=False)
_bypass: ContextVar[bool] = ContextVar("llm_cache_bypass", default=False)


def set_enabled(enabled: bool | None) -> None:
    """Force the cache on or off for this process (tests, the eval CLI). None: use the setting."""
    global _override
    _override = enabled


def is_enabled() -> bool:
    if _bypass.get():
        return False
    if _override is not None:
        return _override
    if get_settings().is_test:
        return False  # tests opt in with set_enabled(True)
    return CacheSettings().enabled


def is_personal(purpose: str) -> bool:
    return any(purpose == p or purpose.startswith(p + ".") for p in PERSONAL_PURPOSES)


def allows(purpose: str) -> bool:
    """Whether a call with this purpose may use the cache right now."""
    if not is_enabled():
        return False
    return not is_personal(purpose) or _fixture_data.get()


@contextmanager
def fixture_data() -> Iterator[None]:
    """The eval runner only: the inputs in this block are labelled fixtures, not a
    real person's data, so personal purposes may use the cache (when it is on)."""
    token = _fixture_data.set(True)
    try:
        yield
    finally:
        _fixture_data.reset(token)


@contextmanager
def bypass() -> Iterator[None]:
    """Calls in this block neither read nor write the cache."""
    token = _bypass.set(True)
    try:
        yield
    finally:
        _bypass.reset(token)


@dataclass(frozen=True)
class CachedReply:
    response: str
    usage: Usage
    original_cost_usd: Decimal | None
    created_at: datetime


async def lookup(request_hash: str) -> CachedReply | None:
    """The stored reply for this hash, or None. A failure to read is a miss."""
    try:
        async with session_scope() as session:
            now = datetime.now(UTC)
            entry = await session.scalar(
                select(LlmCacheEntry).where(
                    LlmCacheEntry.request_hash == request_hash,
                    or_(LlmCacheEntry.expires_at.is_(None), LlmCacheEntry.expires_at > now),
                )
            )
            if entry is None:
                return None
            await session.execute(
                update(LlmCacheEntry)
                .where(LlmCacheEntry.id == entry.id)
                .values(hits=LlmCacheEntry.hits + 1)
            )
            return CachedReply(
                response=entry.response,
                usage=Usage(input_tokens=entry.input_tokens, output_tokens=entry.output_tokens),
                original_cost_usd=entry.original_cost_usd,
                created_at=entry.created_at,
            )
    except Exception:
        logger.exception("llm cache read failed; treating as a miss")
        return None


async def store(
    request_hash: str,
    *,
    kind: str,
    purpose: str,
    model: str,
    prompt_version: str | None,
    response: str,
    usage: Usage,
    cost_usd: Decimal | None,
) -> None:
    """Store a reply. The first reply for a hash wins. A failure to write is logged only."""
    ttl = CacheSettings().ttl_days
    expires = datetime.now(UTC) + timedelta(days=ttl) if ttl else None
    try:
        async with session_scope() as session:
            await session.execute(
                insert(LlmCacheEntry)
                .values(
                    request_hash=request_hash,
                    kind=kind,
                    purpose=purpose,
                    model=model,
                    prompt_version=prompt_version,
                    response=response,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    original_cost_usd=cost_usd,
                    expires_at=expires,
                )
                .on_conflict_do_nothing(index_elements=["request_hash"])
            )
    except Exception:
        logger.exception("llm cache write failed")
