"""Adapter for ``app.matching.judge:judge_pair(profile, preferences, job) -> JudgeVerdict``.

``profile`` is a ``ProfileData``, ``preferences`` a list of ``PreferenceData``
(dealbreakers and preferences together, as stored), ``job`` a ``JobData``
from the fixtures, with their rule-filled structured fields. If P1-S6 ends up
with record types instead, change ``build_call`` here and nothing else.
"""

from __future__ import annotations

from typing import Any

from app.contracts import JobData, JudgeVerdict, PreferenceData, ProfileData


def build_call(case_input: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    profile = ProfileData.model_validate(case_input["profile"])
    preferences = [PreferenceData.model_validate(p) for p in case_input["preferences"]]
    job = JobData.model_validate(case_input["job"])
    return [profile, preferences, job], {}


def to_actual(result: Any) -> dict[str, Any]:
    return JudgeVerdict.model_validate(result).model_dump(mode="json")
