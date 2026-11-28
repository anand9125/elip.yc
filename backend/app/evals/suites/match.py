"""Adapter for ``app.matching.judge:judge_pair(profile, preferences, job) -> JudgeVerdict``.

``profile`` is a ``ProfileData``, ``preferences`` a list of ``PreferenceData``
(dealbreakers and preferences together, as stored), ``job`` a ``JobData``
from the fixtures, with their rule-filled structured fields. If P1-S6 ends up
with record types instead, change ``build_call`` here and nothing else.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from app.contracts import JobData, JudgeVerdict, PreferenceData, ProfileData


def build_call(case_input: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    profile = ProfileData.model_validate(case_input["profile"])
    preferences = [PreferenceData.model_validate(p) for p in case_input["preferences"]]
    job = JobData.model_validate(case_input["job"])
    _JOB.set(case_input["job"])
    return [profile, preferences, job], {}


# The job facts the judge is shown besides the posting text (``render_job``).
# The reason-quality grader is shown only the posting text, so without these it
# marks a true board-stated salary or work mode as "invented". They are added
# to what the grader reads, labelled, and never to what is scored for labels.
BOARD_FACTS = (
    "work_mode",
    "salary_min",
    "salary_max",
    "salary_currency",
    "seniority",
    "country_codes",
)


FACTS_KEY = "job_board_data_given_to_the_assistant"
# Each case runs in its own task (``runner._call``), so this carries the case's
# job from build_call to to_actual without crossing cases.
_JOB: ContextVar[dict[str, Any] | None] = ContextVar("match_case_job", default=None)


def to_actual(result: Any) -> dict[str, Any]:
    actual = JudgeVerdict.model_validate(result).model_dump(mode="json")
    job = _JOB.get()
    if job is not None:
        actual[FACTS_KEY] = {k: job.get(k) for k in BOARD_FACTS if job.get(k) not in (None, [])}
    return actual
