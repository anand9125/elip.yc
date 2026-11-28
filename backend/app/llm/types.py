"""Small types the gateway and its providers share."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, TypedDict


class Message(TypedDict):
    """One chat message. ``role`` is system, user or assistant."""

    role: Literal["system", "user", "assistant"]
    content: str


class ModelTier(StrEnum):
    """Which configured model to use. Callers ask for a tier, not a model name."""

    SMART = "smart"  # LLM_MODEL_SMART: judging, extraction, the agent
    FAST = "fast"  # LLM_MODEL_FAST: cheap, high-volume calls


class EmbedKind(StrEnum):
    DOCUMENT = "document"  # stored text: jobs, profiles
    QUERY = "query"  # a search


# Qwen3-Embedding instructions for a query (decision B27). Documents get no prefix.
JOB_SEARCH_TASK = (
    "Given a job search query or a candidate profile, retrieve job postings that match it"
)
PEOPLE_SEARCH_TASK = (
    "Given a job description or a search for a role, retrieve candidate profiles that fit it"
)


class EmbedLane(StrEnum):
    INTERACTIVE = "interactive"  # a user is waiting: small batches, fails fast when full
    BULK = "bulk"  # ingestion and backfills: large batches, waits when full


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None


@dataclass(frozen=True)
class Completion:
    """What a chat provider returns for one request."""

    text: str
    model: str
    usage: Usage = Usage()


@dataclass(frozen=True)
class EmbeddingSpec:
    """What to store beside a vector so vectors from different models are never mixed."""

    provider: str
    model: str
    version: str
    dim: int
