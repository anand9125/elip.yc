"""A simple real baseline for the match suite: one ``smart``-tier structured call.

Same shape as ``app.matching.judge:judge_pair``. It is the bar the real
match engine (P1-S6) has to beat on the ``match`` golden set::

    make eval suite=match args="--target app.evals.baseline_judge:judge_pair"
"""

from __future__ import annotations

import json

from app import llm
from app.contracts import JobData, JudgeVerdict, PreferenceData, ProfileData
from app.llm import prompts
from app.llm.types import Message, ModelTier

PURPOSE = "eval.baseline_judge"
MAX_DESCRIPTION_CHARS = 8000


def build_messages(
    profile: ProfileData, preferences: list[PreferenceData], job: JobData, system: str
) -> list[Message]:
    person = profile.model_dump(mode="json", exclude={"contact"}, exclude_none=True)
    rules = [p.model_dump(mode="json") for p in preferences]
    posting = {
        "company": job.company.model_dump(mode="json", exclude_none=True),
        "title": job.title,
        "locations": job.locations,
        "salary": (
            f"{job.salary_min}-{job.salary_max} {job.salary_currency}"
            if job.salary_currency
            else None
        ),
        "description": job.description[:MAX_DESCRIPTION_CHARS],
    }
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": (
                f"PROFILE:\n{json.dumps(person, ensure_ascii=False)}\n\n"
                f"DEALBREAKERS AND PREFERENCES:\n{json.dumps(rules, ensure_ascii=False)}\n\n"
                f"JOB:\n{json.dumps(posting, ensure_ascii=False)}"
            ),
        },
    ]


async def judge_pair(
    profile: ProfileData, preferences: list[PreferenceData], job: JobData
) -> JudgeVerdict:
    prompt = prompts.load("evals", "baseline_judge")
    return await llm.structured(
        build_messages(profile, preferences, job, prompt.text),
        JudgeVerdict,
        purpose=PURPOSE,
        model=ModelTier.SMART,
        prompt_version=prompt.version_tag,
    )
