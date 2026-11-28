"""The LLM and embedding gateway.

Everything outside this package uses only what is exported here::

    from app import llm

    text = await llm.chat(messages, purpose="agent.reply")
    async for piece in llm.chat_stream(messages, purpose="agent.reply"): ...
    verdict = await llm.structured(messages, JudgeVerdict, purpose="match.judge")
    vectors = await llm.embed(texts, kind="document", lane="bulk")

No other module imports a provider SDK or calls the embedding server.
"""

from app.llm import cache, prompts
from app.llm import tools as tools
from app.llm.errors import (
    EmbeddingError,
    EmbeddingInputError,
    EmbeddingQueueFullError,
    LlmConfigError,
    LlmError,
    StructuredOutputError,
)
from app.llm.fake import FAKE_EMBEDDING_MODEL, fake_embedding
from app.llm.gateway import (
    chat,
    chat_stream,
    embed,
    embedding_spec,
    embedding_stats,
    fake_llm,
    resolve_model,
    structured,
)
from app.llm.recorder import CostMeter, cost_scope, tagged
from app.llm.spend import recorded_spend
from app.llm.types import (
    JOB_SEARCH_TASK,
    PEOPLE_SEARCH_TASK,
    EmbeddingSpec,
    EmbedKind,
    EmbedLane,
    Message,
    ModelTier,
)

__all__ = [
    "FAKE_EMBEDDING_MODEL",
    "JOB_SEARCH_TASK",
    "PEOPLE_SEARCH_TASK",
    "CostMeter",
    "EmbedKind",
    "EmbedLane",
    "EmbeddingError",
    "EmbeddingInputError",
    "EmbeddingQueueFullError",
    "EmbeddingSpec",
    "LlmConfigError",
    "LlmError",
    "Message",
    "ModelTier",
    "StructuredOutputError",
    "cache",
    "chat",
    "chat_stream",
    "cost_scope",
    "embed",
    "embedding_spec",
    "embedding_stats",
    "fake_embedding",
    "fake_llm",
    "prompts",
    "recorded_spend",
    "resolve_model",
    "structured",
    "tagged",
]
