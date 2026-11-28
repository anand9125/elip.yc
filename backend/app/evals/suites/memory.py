"""Adapter, stub and scorer for the ``memory`` suite.

Target: ``app.agent.memory.extract:extract(text, recent_messages, active)``,
the extraction step without the database. A case gives the new message, the
recent turns and the remembered items (refs ``p1``, ``p2``...). The prior
items become ``PreferenceRecord`` rows whose id encodes the ref
(``UUID(int=n)`` for ``pn``), so the output maps back to refs.

The scorer ``memory_ops`` is registered here because it is specific to this
suite; the runner imports the adapter before it builds the scorers.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from app.agent.memory.extract import Extraction
from app.agent.memory.types import MemoryMessage
from app.contracts import PreferenceRecord
from app.evals.dataset import Case
from app.evals.scorers import SCORERS, CaseScore, Scorer

_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
_PROFILE = uuid.UUID(int=10**6)


def _ref_id(ref: str) -> uuid.UUID:
    return uuid.UUID(int=int(ref.removeprefix("p")))


def _id_ref(value: uuid.UUID) -> str:
    return f"p{value.int}"


def prior_records(prior: list[dict[str, Any]]) -> list[PreferenceRecord]:
    return [
        PreferenceRecord.model_validate(
            {
                **{k: v for k, v in item.items() if k != "id"},
                "id": _ref_id(item["id"]),
                "profile_id": _PROFILE,
                "active": True,
                "created_at": _EPOCH,
                "updated_at": _EPOCH,
            }
        )
        for item in prior
    ]


def build_call(case_input: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    recent = [MemoryMessage.model_validate(m) for m in case_input.get("recent", [])]
    return [case_input["text"], recent, prior_records(case_input.get("prior", []))], {}


def to_actual(result: Any) -> dict[str, Any]:
    assert isinstance(result, Extraction)
    ops = []
    for op in result.operations:
        data = op.data.model_dump(mode="json") if op.data else {}
        ops.append(
            {
                "action": op.action,
                "target": _id_ref(op.target.id) if op.target else None,
                "kind": data.get("kind"),
                "dimension": data.get("dimension"),
                "operator": data.get("operator"),
                "value": data.get("value"),
                "statement": op.statement,
            }
        )
    return {
        "operations": ops,
        "clarify": result.clarify is not None,
        "clarify_text": result.clarify,
        "dropped": [list(d) for d in result.dropped],
    }


async def stub_extract(
    text: str, recent_messages: list[MemoryMessage], active: list[PreferenceRecord]
) -> Extraction:
    """Stores nothing, ever. A floor for recall, and a zero for invented items."""
    return Extraction()


# --- scoring ------------------------------------------------------------------------


def _norm_value(value: Any) -> Any:
    if isinstance(value, list):
        return sorted(str(v).lower() for v in value)
    if isinstance(value, dict) and "amount" in value:
        return (int(value["amount"]), str(value["currency"]).upper())
    if isinstance(value, dict):
        tokens = [*value.get("countries", []), *value.get("cities", [])]
        return sorted(str(t).lower() for t in tokens)
    return str(value).lower() if value is not None else None


def value_correct(expected: dict[str, Any], actual: dict[str, Any]) -> bool | None:
    """None when the value is not scored (dimension 'other', or a close)."""
    if expected["action"] == "close" or expected["dimension"] in (None, "other"):
        return None
    if expected["dimension"] != actual.get("dimension"):
        return False
    want, got = _norm_value(expected["value"]), _norm_value(actual.get("value"))
    if isinstance(want, tuple) and isinstance(got, tuple):
        return bool(want[1] == got[1] and abs(want[0] - got[0]) <= 0.01 * want[0])
    return bool(want == got)


def match_ops(
    expected: list[dict[str, Any]], actual: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Pair expected with actual operations.

    replace and close pair on action and target; add pairs on dimension.
    """
    free = list(actual)
    pairs = []
    for exp in expected:
        for act in free:
            if act["action"] != exp["action"]:
                continue
            if exp["action"] == "add":
                ok = act.get("dimension") == exp["dimension"]
            else:
                ok = act.get("target") == exp["target"]
            if ok:
                pairs.append((exp, act))
                free.remove(act)
                break
    return pairs


class MemoryOps(Scorer):
    """Operation precision and recall, kind, dimension and value accuracy,
    clarify accuracy, and ``unsaid_stored``: stored items (add or replace)
    on a dimension the person did not talk about in that message."""

    name = "memory_ops"

    async def score(self, case: Case, actual: dict[str, Any] | None) -> CaseScore:
        expected = case.expected["operations"]
        got = (actual or {}).get("operations", [])
        pairs = match_ops(expected, got)
        matched = {id(a) for _, a in pairs}
        said = {e["dimension"] for e in expected if e["dimension"]}
        said |= {
            p["dimension"]
            for p in case.input.get("prior", [])
            if p["id"] in {e["target"] for e in expected}
        }
        unsaid = [
            a
            for a in got
            if a["action"] in ("add", "replace")
            and id(a) not in matched
            and a.get("dimension") not in said
        ]
        scored = [(e, a) for e, a in pairs if e["action"] != "close"]
        values = [v for e, a in scored if (v := value_correct(e, a)) is not None]
        clarify_ok = bool((actual or {}).get("clarify")) == bool(case.expected["clarify"])
        metrics: dict[str, float | int | None] = {
            "expected_ops": len(expected),
            "actual_ops": len(got),
            "matched_ops": len(pairs),
            "kind_right": sum(e["kind"] == a.get("kind") for e, a in scored),
            "dimension_right": sum(e["dimension"] == a.get("dimension") for e, a in scored),
            "kind_scored": len(scored),
            "value_right": sum(values),
            "value_scored": len(values),
            "unsaid_stored": len(unsaid),
            "clarify_right": int(clarify_ok),
        }
        passed = (
            actual is not None
            and len(pairs) == len(expected) == len(got)
            and clarify_ok
            and metrics["kind_right"] == len(scored)
        )
        return CaseScore(metrics, passed, {"unsaid": unsaid} if unsaid else {})

    def aggregate(self, scores: list[CaseScore]) -> dict[str, Any]:
        total: dict[str, float] = defaultdict(float)
        for score in scores:
            for key, value in score.metrics.items():
                total[key] += float(value or 0)

        def ratio(num: str, den: str) -> float | None:
            return round(total[num] / total[den], 4) if total[den] else None

        return {
            "op_precision": ratio("matched_ops", "actual_ops") if total["actual_ops"] else 1.0,
            "op_recall": ratio("matched_ops", "expected_ops"),
            "kind_accuracy": ratio("kind_right", "kind_scored"),
            "dimension_accuracy": ratio("dimension_right", "kind_scored"),
            "value_accuracy": ratio("value_right", "value_scored"),
            "clarify_accuracy": round(total["clarify_right"] / len(scores), 4) if scores else None,
            "unsaid_stored": int(total["unsaid_stored"]),
        }


SCORERS.setdefault(MemoryOps.name, MemoryOps)
