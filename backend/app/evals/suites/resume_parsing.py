"""Adapter for ``app.people.parsing:parse_resume_text(text: str) -> ProfileData``."""

from __future__ import annotations

from typing import Any

from app.contracts import ProfileData


def build_call(case_input: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    return [case_input["text"]], {}


def to_actual(result: Any) -> dict[str, Any]:
    return ProfileData.model_validate(result).model_dump(mode="json")
