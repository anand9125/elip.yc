"""Turn a Pydantic model into the strict JSON Schema structured output needs."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

# Keywords strict mode does not need; removing them keeps the schema small.
_DROP = ("title", "default")


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The model's JSON Schema with every object closed and every field required.

    Strict structured output requires ``additionalProperties: false`` and all
    properties listed in ``required`` (optional fields are expressed as
    nullable instead). Validation rules the schema cannot express, such as
    model validators, are enforced afterwards by the gateway, which is what
    the repair retry is for.
    """
    schema = model.model_json_schema()
    _tighten(schema)
    return schema


def _tighten(node: Any) -> None:
    if isinstance(node, list):
        for item in node:
            _tighten(item)
        return
    if not isinstance(node, dict):
        return
    for key in _DROP:
        # "title"/"default" may also be property names, so only drop them
        # where they are schema keywords (their value is not a schema).
        if key in node and not isinstance(node[key], dict):
            del node[key]
    if node.get("type") == "object" or "properties" in node:
        properties = node.get("properties", {})
        node["additionalProperties"] = False
        node["required"] = list(properties.keys())
    for key, value in node.items():
        if key == "properties" and isinstance(value, dict):
            for sub in value.values():
                _tighten(sub)
        else:
            _tighten(value)
