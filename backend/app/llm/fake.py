"""The fake provider: deterministic replies and vectors, no keys, no network.

The whole test suite runs on it (decision B17), and ``make seed`` uses its
vectors. Select it with ``LLM_PROVIDER=fake`` and ``EMBEDDING_PROVIDER=fake``.

Chat replies are a fixed function of the request, so the same prompt always
gives the same text. Tests that need a particular reply register one::

    from app.llm import fake_llm
    fake_llm.on_chat("match.judge", "a canned reply")
    fake_llm.on_structured("match.judge", JudgeVerdict(...))        # or a function
"""

from __future__ import annotations

import datetime as dt
import enum
import hashlib
import json
import math
import re
import types
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from app.llm.providers.base import ChatRequest, StreamChunk
from app.llm.types import Completion, Message, Usage

FAKE_EMBEDDING_MODEL = "fake/token-hash"

ChatReply = str | Callable[[list[Message]], str]
StructuredReply = BaseModel | dict[str, Any] | Callable[[list[Message]], BaseModel | dict[str, Any]]

_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.\-]*")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "with",
        "you",
        "your",
        "we",
        "our",
    ]
)
_PREFIXES = ("search_document: ", "search_query: ")
_INSTRUCT = re.compile(r"\AInstruct: [^\n]*\nQuery: ")


# --- embeddings --------------------------------------------------------------


def fake_embedding(text: str, dim: int = 768) -> list[float]:
    """A deterministic unit vector derived from hashes of the text's words.

    Each word is hashed to a few signed positions and the positions are
    summed, so two texts that share words get similar vectors. That keeps
    retrieval tests meaningful ("python backend" really is nearer to a Python
    job than to a sales job) while staying a pure function of the text.
    The query instruction (and the old ``search_*:`` prefixes) are ignored.
    """
    text = _INSTRUCT.sub("", text, count=1)
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    words = [w for w in _TOKEN.findall(text.lower()) if w not in _STOPWORDS]
    if not words:
        words = [text]  # no usable words: hash the whole text, still deterministic
    vector = [0.0] * dim
    for word in words:
        digest = hashlib.sha256(word.encode("utf-8")).digest()
        for k in range(4):
            position = int.from_bytes(digest[4 * k : 4 * k + 3], "big") % dim
            sign = 1.0 if digest[4 * k + 3] & 1 else -1.0
            vector[position] += sign
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        vector[0], norm = 1.0, 1.0
    return [v / norm for v in vector]


class FakeEmbeddingBackend:
    """Stands in for the TEI server. Counts calls so tests can assert on batching."""

    name = "fake"
    model = FAKE_EMBEDDING_MODEL

    def __init__(self, dim: int = 768) -> None:
        self.dim = dim
        self.batches: list[list[str]] = []

    async def embed_batch(
        self, inputs: list[str], *, max_retries: int, timeout: float | None = None
    ) -> list[list[float]]:
        self.batches.append(list(inputs))
        return [fake_embedding(text, self.dim) for text in inputs]

    async def aclose(self) -> None:
        return None


# --- chat --------------------------------------------------------------------


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _digest(messages: list[Message]) -> str:
    payload = json.dumps(messages, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def example_value(annotation: Any, field: FieldInfo | None = None, depth: int = 0) -> Any:
    """A small valid value for a type: the default canned structured reply."""
    if field is not None:
        for meta in field.metadata:
            min_length = getattr(meta, "min_length", None)
            if min_length and annotation is str:
                return "fake".ljust(int(min_length), "x")
            for bound in ("ge", "gt"):
                value = getattr(meta, bound, None)
                if value is not None and annotation in (int, float):
                    return annotation(value + (1 if bound == "gt" else 0))

    origin = get_origin(annotation)
    if origin is Annotated:
        return example_value(get_args(annotation)[0], field, depth)
    if origin in (Union, types.UnionType):
        options = [a for a in get_args(annotation) if a is not type(None)]
        return example_value(options[0], field, depth) if options else None
    if origin is Literal:
        return get_args(annotation)[0]
    if origin in (list, set, tuple, frozenset):
        return []
    if origin is dict:
        return {}
    if isinstance(annotation, type):
        if issubclass(annotation, BaseModel):
            return example_instance(annotation, depth + 1).model_dump(mode="json")
        if issubclass(annotation, enum.Enum):
            return next(iter(annotation)).value
        if annotation is bool:
            return False
        if annotation is int:
            return 0
        if annotation is float:
            return 0.0
        if annotation is str:
            return "fake"
        if annotation is uuid.UUID:
            return "00000000-0000-7000-8000-000000000000"
        if annotation is dt.datetime:
            return "2026-01-01T00:00:00Z"
        if annotation is dt.date:
            return "2026-01-01"
    return None


def example_instance[T: BaseModel](schema: type[T], depth: int = 0) -> T:
    """Build a valid instance of ``schema`` from its field types.

    Works for plain models. A model whose validators need particular values
    cannot be guessed: register a reply with ``fake_llm.on_structured``.
    """
    if depth > 6:
        raise ValueError(f"{schema.__name__} nests too deeply for a default fake reply")
    values: dict[str, Any] = {}
    for name, field in schema.model_fields.items():
        if not field.is_required():
            continue
        values[field.alias or name] = example_value(field.annotation, field, depth)
    try:
        return schema.model_validate(values)
    except Exception as exc:  # a model validator the generator cannot satisfy
        raise ValueError(
            f"the fake provider cannot build a default {schema.__name__}; "
            f"register one with fake_llm.on_structured(purpose, ...): {exc}"
        ) from exc


class FakeChatProvider:
    """Canned, deterministic chat and structured replies."""

    name = "fake"

    def __init__(self) -> None:
        self._chat: dict[str, ChatReply] = {}
        self._structured: dict[str, StructuredReply] = {}
        self._schemas: dict[str, type[BaseModel]] = {}
        self.requests: list[ChatRequest] = []

    # -- registration ---------------------------------------------------------

    def on_chat(self, purpose: str, reply: ChatReply) -> None:
        self._chat[purpose] = reply

    def on_structured(self, purpose: str, reply: StructuredReply) -> None:
        self._structured[purpose] = reply

    def expect_schema(self, purpose: str, schema: type[BaseModel]) -> None:
        """Called by the gateway so a default reply can be built for ``schema``."""
        self._schemas[purpose] = schema

    def reset(self) -> None:
        self._chat.clear()
        self._structured.clear()
        self._schemas.clear()
        self.requests.clear()

    # -- provider interface ---------------------------------------------------

    def _chat_text(self, request: ChatRequest) -> str:
        reply = self._chat.get(request.purpose)
        if reply is None:
            return f"[fake:{request.purpose}] {_digest(request.messages)[:16]}"
        return reply(request.messages) if callable(reply) else reply

    def _structured_text(self, request: ChatRequest) -> str:
        reply = self._structured.get(request.purpose)
        value: BaseModel | dict[str, Any]
        if reply is None:
            schema = self._schemas.get(request.purpose)
            if schema is None:
                raise ValueError(f"no schema known for purpose {request.purpose!r}")
            value = example_instance(schema)
        elif callable(reply):
            value = reply(request.messages)
        else:
            value = reply
        if isinstance(value, BaseModel):
            return value.model_dump_json()
        return json.dumps(value)

    def _completion(self, request: ChatRequest, text: str) -> Completion:
        prompt = "".join(m["content"] for m in request.messages)
        usage = Usage(
            input_tokens=_estimate_tokens(prompt),
            output_tokens=_estimate_tokens(text),
            cached_input_tokens=0,
        )
        return Completion(text=text, model=f"fake/{request.model}", usage=usage)

    async def complete(self, request: ChatRequest) -> Completion:
        self.requests.append(request)
        if request.json_schema is not None:
            return self._completion(request, self._structured_text(request))
        return self._completion(request, self._chat_text(request))

    async def stream(self, request: ChatRequest) -> AsyncIterator[StreamChunk]:
        self.requests.append(request)
        completion = self._completion(request, self._chat_text(request))
        for piece in re.findall(r"\S+\s*", completion.text):
            yield StreamChunk(text=piece)
        yield StreamChunk(usage=completion.usage, model=completion.model)
