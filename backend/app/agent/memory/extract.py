"""Extraction: one structured call reads a message and proposes changes; code checks them.

The model proposes operations (add, replace, close). Every rule in the
brief that code can check is checked here, after the call, so a wrong
reply cannot store something the person did not say:

- the ``statement`` must be the person's own words from the new message;
- it must not sit in a question or a hypothetical;
- it must not carry a sensitive personal fact;
- the kind follows the wording ("never", "won't", "no X" are dealbreakers;
  "prefer", "would like", "ideally" are preferences; both or neither: the
  model's choice, and when the model is unsure it says preference);
- a value that does not validate as ``PreferenceData`` is dropped and logged;
- a repeat of a remembered item changes nothing;
- replace and close must name a remembered item, once.

This module does not touch the database; ``service`` applies the result.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from app import llm
from app.agent.memory.types import MemoryMessage
from app.contracts import (
    Industry,
    PreferenceData,
    PreferenceDimension,
    PreferenceKind,
    PreferenceOperator,
    PreferenceRecord,
    RoleType,
    Seniority,
)
from app.llm import ModelTier, prompts

logger = logging.getLogger(__name__)

PURPOSE = "agent.memory.extract"
PROMPT = prompts.load("memory", "extract", root=Path(__file__).resolve().parents[1])
PROMPT_VERSION = PROMPT.version_tag
TIER = ModelTier.FAST
RECENT_LIMIT = 6


# --- what the model returns -------------------------------------------------------


class RawOperation(BaseModel):
    """One proposed change. Values are flat so the schema stays simple and strict."""

    action: Literal["add", "replace", "close"]
    target: str | None = Field(description="ref of the remembered item for replace/close")
    kind: Literal["dealbreaker", "preference"] | None
    dimension: (
        Literal[
            "industry",
            "work_mode",
            "location",
            "seniority",
            "salary",
            "role_type",
            "company_size",
            "other",
        ]
        | None
    )
    operator: Literal["in", "not_in", "gte", "lte", "matches"] | None
    values: list[str] = Field(description="for list dimensions and seniority gte/lte")
    countries: list[str] = Field(description="location: ISO alpha-2 codes")
    cities: list[str] = Field(description="location: city names")
    amount: int | None = Field(description="salary: yearly amount in whole units")
    currency: str | None = Field(description="salary: ISO 4217 code")
    text: str | None = Field(description="dimension other: short description")
    weight: float | None
    statement: str = Field(description="the person's own words from the new message")


class RawExtraction(BaseModel):
    operations: list[RawOperation]
    clarify: str | None


# --- what the code keeps ------------------------------------------------------------


@dataclass(frozen=True)
class Operation:
    action: Literal["add", "replace", "close"]
    statement: str
    data: PreferenceData | None = None  # None for close
    target: PreferenceRecord | None = None  # for replace and close


@dataclass
class Extraction:
    operations: list[Operation] = field(default_factory=list)
    clarify: str | None = None
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (statement, reason)


# --- text checks ----------------------------------------------------------------------

_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_FILLER = {
    "a", "an", "the", "i", "i'm", "im", "i'd", "id", "me", "my", "and", "or", "to", "of",
    "in", "on", "at", "for", "is", "it", "be", "am", "are", "yes", "yeah", "yep", "sure",
    "ok", "okay", "please", "that", "this", "sounds", "good", "great", "fine", "thanks",
    "no", "not", "do", "with", "would", "will", "so", "just", "really",
}  # fmt: skip

HARD = re.compile(
    r"\b(never|won't|wont|will not|can't|cant|cannot|can not|refuse|not interested|"
    r"don't want|do not want|not willing|unwilling|under no circumstances|must|only|"
    r"no (?!longer\b|matter\b|problem\b|preference\b|issue\b)[a-z][a-z0-9-]+)\b"
)
SOFT = re.compile(
    r"\b(would like|i'd like|prefer|preferably|ideally|rather|nice to have|would love|"
    r"i'd love|open to|leaning|if possible|happy to|bonus)\b"
)
HYPOTHETICAL = re.compile(
    r"\b(what if|suppose|supposing|hypothetically|imagine|if i were|if i was|"
    r"thinking about whether|not sure if|should i)\b"
)
SENSITIVE = re.compile(
    r"\b(pregnan\w*|religio\w*|church|mosque|temple|synagogue|pray\w*|ramadan|sabbath|"
    r"diagnos\w*|disab\w*|illness|chronic|therapy|therapist|medication|cancer|adhd|autis\w*|"
    r"depress\w*|anxiety|my health|health condition|mental health|surgery|"
    r"kids?|children|child|baby|maternity|paternity|family plans?|start a family|"
    r"married|marriage|wedding|divorc\w*|sexual\w*|gay|lesbian|transgender|caste|"
    r"ethnic\w*|political|muslim|hindu|christian|jewish|sikh)\b"
)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_QUOTES).lower()).strip()


def words(text: str) -> list[str]:
    return _WORD.findall(normalize(text))


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.translate(_QUOTES))
    return [p.strip() for p in parts if p.strip()]


def grounded(statement: str, message: str) -> bool:
    """The statement is the person's own words from ``message``."""
    said = words(statement)
    content = [w for w in said if w not in _FILLER]
    if not content:
        return False
    if " ".join(said) in " ".join(words(message)):
        return True
    have = set(words(message))
    return sum(w in have for w in content) / len(content) >= 0.8


def sentence_of(statement: str, message: str) -> str:
    """The sentence of ``message`` the statement comes from (best word overlap)."""
    want = set(words(statement))
    best, best_hits = message, -1
    for sentence in sentences(message):
        hits = len(want & set(words(sentence)))
        if hits > best_hits:
            best, best_hits = sentence, hits
    return best


def kind_from_wording(statement: str, proposed: PreferenceKind) -> PreferenceKind:
    text = normalize(statement)
    hard, soft = bool(HARD.search(text)), bool(SOFT.search(text))
    if hard and not soft:
        return PreferenceKind.DEALBREAKER
    if soft and not hard:
        return PreferenceKind.PREFERENCE
    if hard and soft:
        return PreferenceKind.PREFERENCE  # mixed wording: unsure, so a preference
    return proposed


def is_sensitive(*texts: str | None) -> bool:
    return any(t and SENSITIVE.search(normalize(t)) for t in texts)


# --- building values ------------------------------------------------------------------


def build_data(raw: RawOperation) -> PreferenceData:
    """The ``PreferenceData`` a raw operation describes. Raises ``ValueError``."""
    if raw.kind is None or raw.dimension is None or raw.operator is None:
        raise ValueError("kind, dimension and operator are required")
    dim = PreferenceDimension(raw.dimension)
    op = PreferenceOperator(raw.operator)
    value: Any
    if dim is PreferenceDimension.OTHER:
        value = (raw.text or "").strip()
    elif dim is PreferenceDimension.LOCATION:
        value = {
            "countries": sorted({c.strip().upper() for c in raw.countries if c.strip()}),
            "cities": [c.strip() for c in raw.cities if c.strip()],
        }
    elif dim is PreferenceDimension.SALARY:
        value = {"amount": raw.amount, "currency": (raw.currency or "").strip().upper()}
    elif dim is PreferenceDimension.SENIORITY and op in (
        PreferenceOperator.GTE,
        PreferenceOperator.LTE,
    ):
        if len(raw.values) != 1:
            raise ValueError("seniority gte/lte takes exactly one level")
        value = raw.values[0].strip().lower()
    else:
        value = sorted({v.strip().lower() for v in raw.values if v.strip()})
    kind = kind_from_wording(raw.statement, PreferenceKind(raw.kind))
    weight = 1.0 if kind is PreferenceKind.DEALBREAKER else min(max(raw.weight or 0.5, 0.0), 1.0)
    try:
        return PreferenceData.model_validate(
            {
                "kind": kind,
                "dimension": dim,
                "operator": op,
                "value": value,
                "weight": weight,
                "statement": raw.statement.strip(),
            }
        )
    except ValidationError as exc:
        raise ValueError(
            f"{exc.error_count()} validation error(s): {exc.errors()[0]['msg']}"
        ) from exc


def same_rule(a: PreferenceData, b: PreferenceData) -> bool:
    """The same remembered thing (the statement may be worded differently)."""

    def key(p: PreferenceData) -> tuple[Any, ...]:
        dumped = p.model_dump(mode="json")
        value = dumped["value"]
        if isinstance(value, str):
            value = normalize(value)
        return (p.kind, p.dimension, p.operator, repr(value))

    return key(a) == key(b)


# Dimensions where a second active rule with the same operator can only be a change of mind.
_SINGLE_VALUED = {
    (PreferenceDimension.SALARY, PreferenceOperator.GTE),
    (PreferenceDimension.SALARY, PreferenceOperator.LTE),
    (PreferenceDimension.SENIORITY, PreferenceOperator.GTE),
    (PreferenceDimension.SENIORITY, PreferenceOperator.LTE),
    (PreferenceDimension.WORK_MODE, PreferenceOperator.IN),
}


# --- the call -------------------------------------------------------------------------


def refs(active: list[PreferenceRecord]) -> dict[str, PreferenceRecord]:
    return {f"p{n}": record for n, record in enumerate(active, start=1)}


def _describe(record: PreferenceRecord) -> str:
    value = record.model_dump(mode="json")["value"]
    return (
        f"{record.kind.value} | {record.dimension.value} {record.operator.value} {value} | "
        f'"{record.statement}"'
    )


def build_messages(
    text: str, recent: list[MemoryMessage], active: list[PreferenceRecord]
) -> list[llm.Message]:
    system = PROMPT.render(
        industries=", ".join(m.value for m in Industry),
        role_types=", ".join(m.value for m in RoleType),
        seniorities=", ".join(m.value for m in Seniority),
    )
    remembered = "\n".join(f"{ref}: {_describe(r)}" for ref, r in refs(active).items())
    history = "\n".join(f"{m.role}: {m.content}" for m in recent[-RECENT_LIMIT:])
    user = (
        f"Remembered now:\n{remembered or '(nothing)'}\n\n"
        f"Recent conversation (context only, do not store from it):\n{history or '(none)'}\n\n"
        f"NEW MESSAGE from the person:\n{text}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


async def call_model(
    text: str,
    recent: list[MemoryMessage],
    active: list[PreferenceRecord],
    *,
    model: ModelTier | str = TIER,
) -> RawExtraction:
    return await llm.structured(
        build_messages(text, recent, active),
        RawExtraction,
        purpose=PURPOSE,
        model=model,
        prompt_version=PROMPT_VERSION,
    )


def check(raw: RawExtraction, text: str, active: list[PreferenceRecord]) -> Extraction:
    """Apply every code-checkable rule to the model's proposal."""
    out = Extraction(clarify=(raw.clarify or "").strip() or None)
    by_ref = refs(active)
    by_id = {str(r.id): r for r in active}
    used_targets: set[uuid.UUID] = set()
    planned: list[PreferenceData] = []

    def drop(statement: str, reason: str) -> None:
        logger.info("memory: dropped a proposed change", extra={"reason": reason})
        out.dropped.append((statement, reason))

    for op in raw.operations:
        statement = op.statement.strip()
        if not grounded(statement, text):
            drop(statement, "not the person's words in this message")
            continue
        sentence = sentence_of(statement, text)
        if op.action != "close":
            if sentence.rstrip().endswith("?"):
                drop(statement, "a question")
                continue
            if HYPOTHETICAL.search(normalize(sentence)):
                drop(statement, "a hypothetical")
                continue
        # The whole sentence counts: "I'm pregnant, so I can't start before March"
        # must not store the start date either.
        if is_sensitive(statement, sentence, op.text, *op.values):
            drop(statement, "sensitive personal fact")
            continue

        target = None
        if op.target:
            target = by_ref.get(op.target.strip()) or by_id.get(op.target.strip())
        if op.action in ("replace", "close"):
            if target is None:
                if op.action == "close":
                    drop(statement, "close names no remembered item")
                    continue
                op = op.model_copy(update={"action": "add"})  # replace of nothing is an add
            elif target.id in used_targets:
                drop(statement, "second change to the same item")
                continue

        if op.action == "close":
            assert target is not None
            used_targets.add(target.id)
            out.operations.append(Operation("close", statement, target=target))
            continue

        try:
            data = build_data(op)
        except ValueError as exc:
            drop(statement, f"value does not validate: {exc}")
            logger.warning("memory: proposed value does not validate", extra={"error": str(exc)})
            continue
        if any(same_rule(data, p) for p in planned):
            drop(statement, "duplicate in this message")
            continue

        if op.action == "add":
            if any(same_rule(data, r) for r in active):
                drop(statement, "repeats a remembered item")
                continue
            # A second salary floor (or seniority bound, or work-mode list) is a change of mind.
            if (data.dimension, data.operator) in _SINGLE_VALUED:
                clash = next(
                    (
                        r
                        for r in active
                        if (r.dimension, r.operator) == (data.dimension, data.operator)
                        and r.id not in used_targets
                    ),
                    None,
                )
                if clash is not None:
                    target = clash
                    op = op.model_copy(update={"action": "replace"})
        elif target is not None and same_rule(data, target):
            drop(statement, "repeats the item it would replace")
            continue

        planned.append(data)
        if op.action == "replace" and target is not None:
            used_targets.add(target.id)
            out.operations.append(Operation("replace", statement, data=data, target=target))
        else:
            out.operations.append(Operation("add", statement, data=data))

    if out.clarify and is_sensitive(out.clarify):
        out.clarify = None
    return out


async def extract(
    text: str,
    recent_messages: list[MemoryMessage],
    active: list[PreferenceRecord],
    *,
    model: ModelTier | str = TIER,
) -> Extraction:
    """What the new message changes. No database access."""
    if not words(text):
        return Extraction()
    raw = await call_model(text, recent_messages, active, model=model)
    return check(raw, text, active)
