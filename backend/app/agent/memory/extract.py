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


# Work-mode words. A statement about remote, hybrid or office days is a work_mode
# rule even when the model filed it under ``other`` (P2-S8).
_REMOTE = re.compile(r"\b(remote|remotely|from home|wfh|work from anywhere|distributed)\b")
_HYBRID = re.compile(r"\bhybrid\b|\b(one|two|three|four|1|2|3|4) days? (a|per) week\b")
_OFFICE = re.compile(
    r"\b(on[- ]?site|in-?office|in the office|office week|office five days|"
    r"office every day|five days? (a|per) week|5 days? (a|per) week)\b"
)
_NEGATED_OFFICE = re.compile(
    r"\b(no|not|never|don't|do not|won't|will not|can't|cannot|nothing)\b[^.;]*?"
    r"\b(on[- ]?site|in-?office|office|five days?|5 days?)\b"
)


_MANAGING = re.compile(r"\b(manag\w*|lead(ing)? (a )?team|people manag\w*|direct reports?)\b")


def work_mode_from_wording(statement: str) -> tuple[PreferenceOperator, list[str]] | None:
    """The work_mode rule a statement states, or None when it is not about work mode."""
    text = normalize(statement)
    remote, hybrid = bool(_REMOTE.search(text)), bool(_HYBRID.search(text))
    office = bool(_OFFICE.search(text))
    if office and _NEGATED_OFFICE.search(text):
        return PreferenceOperator.NOT_IN, ["onsite"]
    if remote or hybrid:
        modes = [m for m, on in (("hybrid", hybrid), ("remote", remote)) if on]
        return PreferenceOperator.IN, sorted(modes)
    if office:
        return PreferenceOperator.IN, ["onsite"]
    return None


# The words that name each level, so a seniority rule is stored only when the
# person said that level (L2: "lead or principal" is not "staff").
_LEVEL_WORDS: dict[str, re.Pattern[str]] = {
    "intern": re.compile(r"\bintern(ship)?s?\b"),
    "entry": re.compile(r"\b(entry|junior|jr|graduate|grad|new grad|fresher)\b"),
    "mid": re.compile(r"\b(mid|mid-level|intermediate)\b"),
    "senior": re.compile(r"\b(senior|sr)\b"),
    "staff": re.compile(r"\bstaff\b"),
    "manager": re.compile(r"\b(manager|management|managing|em)\b"),
    "director": re.compile(r"\b(director|head of)\b"),
    "executive": re.compile(r"\b(vp|vice president|chief|c-level|cto|ceo|cpo|coo|executive)\b"),
}


def level_said(statement: str, levels: list[str]) -> bool:
    """Every level in ``levels`` is named in the person's words."""
    text = normalize(statement)
    return all(
        (pattern := _LEVEL_WORDS.get(level)) is not None and pattern.search(text)
        for level in levels
    )


_PAST = re.compile(r"\b(was|were|used to|had|last job|previous|before)\b")
# "Remote or hybrid is fine": a soft work-mode statement the model may leave out.
_ACCEPTS = re.compile(
    r"\b(is fine|are fine|fine with|fine by me|works for me|work for me|okay|ok|open to|"
    r"happy with|happy to|prefer|would like|i'd like|ideally|either)\b"
)


def soft_work_mode(text: str) -> tuple[str, list[str]] | None:
    """(the sentence, the modes) when ``text`` softly accepts a work mode."""
    for sentence in sentences(text):
        folded = normalize(sentence)
        if sentence.rstrip().endswith("?") or HYPOTHETICAL.search(folded):
            continue
        if not _ACCEPTS.search(folded) or HARD.search(folded) or _PAST.search(folded):
            continue
        mode = work_mode_from_wording(sentence)
        # Only remote and hybrid: "on-site is fine now" is a change of mind the
        # model must handle (it closes the remembered rule).
        if mode is not None and mode[0] is PreferenceOperator.IN and "onsite" not in mode[1]:
            return sentence.strip(), mode[1]
    return None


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
    values = raw.values
    if dim is PreferenceDimension.OTHER and (mode := work_mode_from_wording(raw.statement)):
        # "Remote, or hybrid at most two days a week" is a work_mode rule, not ``other``.
        dim, (op, values) = PreferenceDimension.WORK_MODE, mode
    levels = {m.value for m in Seniority}
    if (
        dim is PreferenceDimension.SENIORITY
        and values
        and all(v.strip().lower() in levels for v in values)
        and (len(values) == 1 or op not in (PreferenceOperator.GTE, PreferenceOperator.LTE))
        and not level_said(raw.statement, [v.strip().lower() for v in values])
    ):
        # The ladder has no "lead" or "principal": keep the person's own words (L2).
        dim, op = PreferenceDimension.OTHER, PreferenceOperator.MATCHES
        other_text = f"level: {raw.statement.strip()}"
    elif (
        dim is PreferenceDimension.ROLE_TYPE
        and "people" in [v.strip().lower() for v in values]
        and _MANAGING.search(normalize(raw.statement))
    ):
        # role_type "people" is HR; "I don't want to manage people" is about the job's
        # shape, which only ``other`` can hold.
        dim, op = PreferenceDimension.OTHER, PreferenceOperator.MATCHES
        other_text = raw.text or raw.statement
    else:
        other_text = raw.text or ""
    if dim is PreferenceDimension.OTHER:
        value = other_text.strip()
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
        if len(values) != 1:
            raise ValueError("seniority gte/lte takes exactly one level")
        value = values[0].strip().lower()
    else:
        value = sorted({v.strip().lower() for v in values if v.strip()})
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
        if any(normalize(p.statement) == normalize(data.statement) for p in planned):
            # One phrase must not become two rules with the same words (P2-S8).
            drop(statement, "same words as another change in this message")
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

        if op.action == "replace" and target is not None:
            data = _sensible_replacement(data, target)
        planned.append(data)
        if op.action == "replace" and target is not None:
            used_targets.add(target.id)
            out.operations.append(Operation("replace", statement, data=data, target=target))
        else:
            out.operations.append(Operation("add", statement, data=data))

    out.operations = _one_rule_per_wish(out.operations, drop)
    _add_soft_work_mode(out, text, active)
    if out.clarify and is_sensitive(out.clarify):
        out.clarify = None
    return out


def _add_soft_work_mode(out: Extraction, text: str, active: list[PreferenceRecord]) -> None:
    """ "Remote or hybrid is fine" is a work-mode preference, stored and acknowledged
    even when the model returned nothing for it (P2-S9)."""
    if any(
        o.data is not None and o.data.dimension is PreferenceDimension.WORK_MODE
        for o in out.operations
    ):
        return
    if any(
        o.action == "close"
        and o.target is not None
        and o.target.dimension is PreferenceDimension.WORK_MODE
        for o in out.operations
    ):
        return
    found = soft_work_mode(text)
    if found is None:
        return
    sentence, modes = found
    if is_sensitive(sentence):
        return
    data = PreferenceData(
        kind=PreferenceKind.PREFERENCE,
        dimension=PreferenceDimension.WORK_MODE,
        operator=PreferenceOperator.IN,
        value=modes,
        weight=0.5,
        statement=sentence,
    )
    if any(same_rule(data, r) for r in active):
        return
    current = next(
        (
            r
            for r in active
            if (r.dimension, r.operator) == (PreferenceDimension.WORK_MODE, PreferenceOperator.IN)
        ),
        None,
    )
    if current is not None:
        out.operations.append(Operation("replace", sentence, data=data, target=current))
    else:
        out.operations.append(Operation("add", sentence, data=data))


_LIST_DIMENSIONS = {
    PreferenceDimension.INDUSTRY,
    PreferenceDimension.WORK_MODE,
    PreferenceDimension.ROLE_TYPE,
    PreferenceDimension.COMPANY_SIZE,
    PreferenceDimension.SENIORITY,
}


def _one_rule_per_wish(ops: list[Operation], drop: Any) -> list[Operation]:
    """ "Stay in engineering and never move to product" is one rule, ``in
    [engineering]``: an ``in`` list already excludes everything else, so a
    ``not_in`` on the same dimension from the same message adds nothing. When
    the dropped one was the replace, the ``in`` takes over its target."""
    out: list[Operation] = []
    # Two list rules on the same dimension and operator from one message are one
    # wish ("Remote, or hybrid" and "hybrid at most two days a week"): merge them.
    for op in ops:
        d = op.data
        twin = next(
            (
                o
                for o in out
                if d is not None
                and o.data is not None
                and d.dimension in _LIST_DIMENSIONS
                and isinstance(d.value, list)
                and isinstance(o.data.value, list)
                and (o.data.dimension, o.data.operator) == (d.dimension, d.operator)
            ),
            None,
        )
        if twin is None or twin.data is None or d is None:
            out.append(op)
            continue
        merged = sorted({*map(str, twin.data.value), *map(str, d.value)})
        out[out.index(twin)] = Operation(
            "replace" if op.action == "replace" or twin.action == "replace" else "add",
            twin.statement,
            data=PreferenceData.model_validate({**twin.data.model_dump(), "value": merged}),
            target=twin.target or op.target,
        )
        drop(op.statement, "merged with another change on the same dimension")
    for neg in list(out):
        d = neg.data
        if d is None or d.operator is not PreferenceOperator.NOT_IN:
            continue
        if d.dimension not in _LIST_DIMENSIONS:
            continue
        pos = next(
            (
                o
                for o in out
                if o.data is not None
                and o.data.dimension is d.dimension
                and o.data.operator is PreferenceOperator.IN
                and not set(map(str, o.data.value)) & set(map(str, d.value))
                # A soft "remote is best, hybrid is fine" excludes nothing, so it
                # does not imply a hard "never on site" (L6): keep the dealbreaker.
                and not (
                    d.kind is PreferenceKind.DEALBREAKER
                    and o.data.kind is not PreferenceKind.DEALBREAKER
                )
            ),
            None,
        )
        if pos is None:
            continue
        out.remove(neg)
        drop(neg.statement, "implied by an 'only' rule on the same dimension")
        if neg.action == "replace" and pos.action == "add" and neg.target is not None:
            out[out.index(pos)] = Operation(
                "replace", pos.statement, data=pos.data, target=neg.target
            )
    return out


def _sensible_replacement(data: PreferenceData, target: PreferenceRecord) -> PreferenceData:
    """A replacement that only lifts part of a remembered list keeps the old words
    with the change, so the rule reads sensibly: "I'm done with fintech, please
    nothing in payments or lending." becomes that sentence followed by
    "(changed: fintech is fine again)" while the value keeps the rest."""
    if (
        data.dimension is not target.dimension
        or data.operator is not target.operator
        or data.dimension not in _LIST_DIMENSIONS
        or not isinstance(data.value, list)
        or not isinstance(target.value, list)
    ):
        return data
    new, old = set(map(str, data.value)), set(map(str, target.value))
    if not new or not new < old:
        return data
    statement = f"{target.statement.rstrip()} (changed: {data.statement.strip()})"
    return data.model_copy(update={"statement": statement})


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
