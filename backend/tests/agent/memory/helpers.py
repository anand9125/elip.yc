"""Build fake model replies for the memory tests."""

from __future__ import annotations

from typing import Any

from app.agent.memory.extract import RawExtraction, RawOperation


def raw_op(
    action: str = "add",
    *,
    statement: str,
    target: str | None = None,
    kind: str | None = "dealbreaker",
    dimension: str | None = "work_mode",
    operator: str | None = "not_in",
    values: list[str] | None = None,
    countries: list[str] | None = None,
    cities: list[str] | None = None,
    amount: int | None = None,
    currency: str | None = None,
    text: str | None = None,
    weight: float | None = None,
) -> RawOperation:
    return RawOperation.model_validate(
        {
            "action": action,
            "target": target,
            "kind": kind,
            "dimension": dimension,
            "operator": operator,
            "values": values if values is not None else (["onsite"] if action != "close" else []),
            "countries": countries or [],
            "cities": cities or [],
            "amount": amount,
            "currency": currency,
            "text": text,
            "weight": weight,
            "statement": statement,
        }
    )


def from_expected(op: dict[str, Any], statement: str) -> RawOperation:
    """What a perfect model would return for one labelled operation."""
    value = op.get("value")
    fields: dict[str, Any] = {"values": []}
    if op["dimension"] == "other":
        fields["text"] = statement
    elif op["dimension"] == "location":
        fields["countries"] = value["countries"]
        fields["cities"] = value["cities"]
    elif op["dimension"] == "salary":
        fields["amount"] = value["amount"]
        fields["currency"] = value["currency"]
    elif isinstance(value, str):
        fields["values"] = [value]
    elif isinstance(value, list):
        fields["values"] = value
    return raw_op(
        op["action"],
        statement=statement,
        target=op["target"],
        kind=op["kind"],
        dimension=op["dimension"],
        operator=op["operator"],
        **fields,
    )


def reply(*ops: RawOperation, clarify: str | None = None) -> RawExtraction:
    return RawExtraction(operations=list(ops), clarify=clarify)
