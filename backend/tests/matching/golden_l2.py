# ruff: noqa: T201  (a command-line tool: printing is its output)
"""Build ``match`` golden set v4: v3 plus the B47 cases (L2).

Not a test. Run from ``backend/`` on a session database with the real index::

    uv run python -m tests.matching.golden_l2

Each new case is a real job that is on site or hybrid and names only a
country, paired with a fixture person who has a home city in that country and
has not said they would relocate. Under B47 every one is set aside
(``ruled_out``, ``location_rule``). The first is the BitGo case from the
P2-S9 walk, with the rules Priya gave in that walk (no crypto dealbreaker, so
only the location decides it).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from app.contracts import PreferenceData
from app.core.db import dispose_engine, session_scope
from app.jobs import service as jobs
from app.matching import reach
from tests.matching.golden_v2 import GOLDEN, person, snapshot

# (slug, job id, why the person might want it apart from where it is)
PAIRS: list[tuple[str, str, str]] = [
    ("priya-nair", "01a22212-0ed3-7612-a081-0ca601fde11b", "product designer, her craft"),
    ("asha-rao", "01a2221f-372b-7028-9001-2e30a130859c", "senior backend-leaning engineer"),
    ("kabir-malhotra", "01a22215-9221-716b-9e2c-25d86d9c0f4d", "engineering, a step off"),
    ("sneha-kulkarni", "01a22215-9221-717b-887f-d93f9474d6e3", "engineering, QA"),
    ("emily-carter", "01a22222-ea42-711c-acfe-6418a9d7fc06", "senior PM, B2B software"),
    ("marcus-johnson", "01a22222-ea42-7110-8320-cd2ac69f62e4", "enterprise sales"),
]

# Priya's rules as she gave them in the P2-S9 walk, after she dropped "no fully onsite".
WALK_PRIYA = [
    {
        "kind": "dealbreaker",
        "dimension": "industry",
        "operator": "not_in",
        "value": ["gaming"],
        "weight": 1.0,
        "statement": "I'd never work on gambling or betting.",
    },
    {
        "kind": "dealbreaker",
        "dimension": "other",
        "operator": "matches",
        "value": "will not relocate",
        "weight": 1.0,
        "statement": "I will not relocate, I'm staying in Mumbai.",
    },
    {
        "kind": "preference",
        "dimension": "role_type",
        "operator": "in",
        "value": ["design"],
        "weight": 0.8,
        "statement": "Product design roles.",
    },
    {
        "kind": "preference",
        "dimension": "industry",
        "operator": "in",
        "value": ["healthcare"],
        "weight": 0.6,
        "statement": "Healthtech if I can.",
    },
]


async def _cases() -> list[dict[str, Any]]:
    out = []
    async with session_scope() as session:
        for slug, job_id, why in PAIRS:
            profile, prefs = person(slug)
            if slug == "priya-nair":
                prefs = [PreferenceData.model_validate(p) for p in WALK_PRIYA]
            job = await jobs.get(session, uuid.UUID(job_id))
            where = reach.check(reach.place_of(profile, prefs), job)
            assert where.blocks, (slug, job.title, where)
            mode = "on site" if job.work_mode and job.work_mode.value == "onsite" else "hybrid"
            out.append(
                {
                    "id": f"{slug}--b47-{job_id[-12:]}",
                    "tags": [slug, "b47", "location"],
                    "input": {
                        "profile": profile.model_dump(mode="json"),
                        "preferences": [p.model_dump(mode="json") for p in prefs],
                        "job": snapshot(job),
                    },
                    "expected": {
                        "status": "ruled_out",
                        "label": "ruled_out",
                        "dealbreaker_broken": False,
                        "dealbreaker": None,
                        "location_rule": True,
                        "reason": f"{job.company.name} {job.title}: {mode}, names only"
                        f" {', '.join(job.locations)}; {profile.location} is not named and"
                        f" the person will not move ({why} otherwise).",
                        "difficulty": "clear",
                        "to_check": [],
                    },
                }
            )
    await dispose_engine()
    return out


def main() -> None:
    v3 = json.loads((GOLDEN / "dataset.v3.json").read_text())
    new = asyncio.run(_cases())
    data = {
        **v3,
        "version": "v4",
        "created": "2026-11-29",
        "agreement": {
            **v3["agreement"],
            "v4_added": {
                "pairs": len(new),
                "labelled_by": "L2 alone, by rule B47 (every one is set aside)",
            },
        },
        "cases": [*v3["cases"], *new],
    }
    (GOLDEN / "dataset.v4.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print(f"v4: {len(data['cases'])} cases ({len(new)} new)")


if __name__ == "__main__":
    main()
