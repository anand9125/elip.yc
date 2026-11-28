"""Work mode without an LLM: a deterministic rule for postings that state it plainly.

It fills ``work_mode`` only where it is unknown, and only from signals that
leave no room for doubt:

* a board location that says remote ("Remote", "Remote - US", "UK (Remote)");
* a LinkedIn tag in the text: ``#LI-Remote``, ``#LI-Hybrid``, ``#LI-Onsite``;
* a sentence that names the arrangement: "N days a week in the office",
  "this is a hybrid role", "this role is fully remote", "office-based role".

When the signals disagree (a "Remote" location and "3 days in the office"),
nothing is filled: the rule never guesses. Each fill is recorded on the job
in ``source_facts["work_mode_rule"]`` with the rule version and the matched
text, so it can be told apart from the board and the enrichment model.

Apply it to the index (only open jobs whose ``work_mode`` is NULL)::

    uv run python -m app.jobs.work_mode_rule measure   # on the job_enrichment golden set
    uv run python -m app.jobs.work_mode_rule apply [--dry-run]
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.contracts import WorkMode

RULE_VERSION = "work-mode-rule.v1"
FACT_KEY = "work_mode_rule"

_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "1": 1, "2": 2, "3": 3, "4": 4}
_NUMBERS["5"] = 5
_N = r"(one|two|three|four|five|[1-5])"

_LOCATION_REMOTE = re.compile(r"\bremote\b", re.IGNORECASE)
# A location that also names an office arrangement is not a plain remote.
_LOCATION_NOT_REMOTE = re.compile(r"\b(hybrid|office|on-?site|non-?remote)\b", re.IGNORECASE)

_TAGS: list[tuple[re.Pattern[str], WorkMode]] = [
    (re.compile(r"#LI-Remote\b", re.IGNORECASE), WorkMode.REMOTE),
    (re.compile(r"#LI-Hybrid\b", re.IGNORECASE), WorkMode.HYBRID),
    (re.compile(r"#LI-(Onsite|On-site|Office)\b", re.IGNORECASE), WorkMode.ONSITE),
]

_DAYS_IN_OFFICE = re.compile(
    rf"\b{_N}(?:\s*(?:\+|or more|to {_N}|-{_N}))?\s+days?\s+(?:a|per|each)\s+week\s+"
    r"(?:in|at|from)\s+(?:the|our|an?)\s+(?:\w+\s+)?office\b"
    rf"|\b{_N}\s+days?\s+(?:in|at)\s+(?:the|our)\s+office\b"
    rf"|\bin[- ]office\s+{_N}\s+days?\b",
    re.IGNORECASE,
)
_SENTENCES: list[tuple[re.Pattern[str], WorkMode]] = [
    (
        re.compile(
            r"(?:\b(?:this|the)\s+(?:is\s+an?\s+|role\s+is\s+(?:an?\s+)?|position\s+is\s+(?:an?\s+)?)"
            r"hybrid\s+(?:role|position|job)\b"
            r"|\b(?:role|position|job)\s+is\s+hybrid\b)"
            # ...and the sentence goes on about where ("a hybrid role at the
            # intersection of data and engineering" is about the work, not the place).
            r"(?=[^.\n]{0,100}\b(?:office|days?|home|week|on-?site|in[- ]person|based)\b)",
            re.IGNORECASE,
        ),
        WorkMode.HYBRID,
    ),
    (
        re.compile(
            r"\b(?:fully|100%|100 percent)\s+remote\b"
            r"|\b(?:this|the)\s+(?:role|position|job)\s+is\s+(?:a\s+)?remote\b"
            r"|\bthis\s+is\s+an?\s+(?:fully\s+)?remote\s+(?:role|position|job)\b",
            re.IGNORECASE,
        ),
        WorkMode.REMOTE,
    ),
    (
        re.compile(
            r"\b(?:this|the)\s+(?:role|position|job)\s+is\s+(?:fully\s+|100%\s+)?"
            r"(?:on-?site|office[- ]based|in[- ]office)\b"
            r"|\bthis\s+is\s+an?\s+(?:fully\s+)?(?:on-?site|office[- ]based|in[- ]office)\s+"
            r"(?:role|position|job)\b",
            re.IGNORECASE,
        ),
        WorkMode.ONSITE,
    ),
]


# Words in the text that cast doubt on a tag or sentence for that mode. A
# recruiter's #LI-Remote on a "come to the office on Mondays" posting is not
# plain, so the rule stays silent.
_CONTRARY: dict[WorkMode, re.Pattern[str]] = {
    WorkMode.REMOTE: re.compile(
        r"\b(hybrid|in[- ]person|in the office|on-?site|office[- ]based|from (?:our|the) offices?"
        r"|days? (?:a|per) week)\b",
        re.IGNORECASE,
    ),
    WorkMode.HYBRID: re.compile(r"\b(remote|work from anywhere|on-?site only)\b", re.IGNORECASE),
    WorkMode.ONSITE: re.compile(
        r"\b(remote|hybrid|work from home|wfh|flexible working|anchor days?"
        r"|(?:mon|tues|wednes|thurs|fri)days)\b",
        re.IGNORECASE,
    ),
}


@dataclass(frozen=True)
class RuleHit:
    work_mode: WorkMode | None  # None: a signal the rest of the text contradicts
    evidence: str  # the matched text, so a person can check it

    def fact(self) -> dict[str, str | None]:
        return {
            "value": self.work_mode.value if self.work_mode else None,
            "evidence": self.evidence,
            "version": RULE_VERSION,
        }


def _signals(locations: Sequence[str], description: str) -> list[RuleHit]:
    hits: list[RuleHit] = []
    found: list[RuleHit] = []
    if any(_LOCATION_NOT_REMOTE.search(loc) for loc in locations):
        # "In-Office" or "Hybrid" next to "Remote India": the board itself is unsure.
        hits.extend(RuleHit(None, f"location: {loc}") for loc in locations)
    for loc in locations:
        if _LOCATION_REMOTE.search(loc):
            found.append(RuleHit(WorkMode.REMOTE, f"location: {loc}"))
            break
    for pattern, mode in _TAGS:
        m = pattern.search(description)
        if m:
            found.append(RuleHit(mode, m.group(0)))
    m = _DAYS_IN_OFFICE.search(description)
    if m:
        numbers = [_NUMBERS[g.lower()] for g in m.groups() if g]
        mode = WorkMode.ONSITE if numbers and min(numbers) >= 5 else WorkMode.HYBRID
        found.append(RuleHit(mode, m.group(0)))
    for pattern, mode in _SENTENCES:
        m = pattern.search(description)
        if m:
            found.append(RuleHit(mode, m.group(0)))
    for hit in found:
        # The matched text itself is not counted against it ("3 days a week in the office").
        rest = description.replace(hit.evidence, " ")
        if hit.work_mode is WorkMode.HYBRID and _DAYS_IN_OFFICE.search(rest):
            rest = _DAYS_IN_OFFICE.sub(" ", rest)
        if hit.work_mode is None or _CONTRARY[hit.work_mode].search(rest):
            hits.append(RuleHit(None, hit.evidence))
        else:
            hits.append(hit)
    return hits


def infer_work_mode(locations: Sequence[str], description: str) -> RuleHit | None:
    """The work mode the posting states plainly, or None when it does not (or contradicts itself)."""
    hits = _signals(locations, description)
    modes = {h.work_mode for h in hits}
    if len(modes) != 1 or None in modes:
        return None
    return hits[0]


def fill(
    current: WorkMode | str | None, locations: Sequence[str], description: str
) -> RuleHit | None:
    """The rule's value for a job, but only when its ``work_mode`` is unknown."""
    if current:
        return None
    return infer_work_mode(locations, description)


def apply_to_job(job: Any) -> RuleHit | None:
    """Run the rule on one ``jobs`` row after enrichment (P2-S8): fill ``work_mode``
    when it is still unknown and record the fact; when enrichment has set it, drop
    a fact left from an earlier version of the posting. Returns the fill, if any."""
    facts = dict(job.source_facts or {})
    if job.work_mode:
        if FACT_KEY in facts and facts[FACT_KEY].get("value") != job.work_mode:
            facts.pop(FACT_KEY)
            job.source_facts = facts
        return None
    hit = infer_work_mode(job.locations or [], job.description or "")
    if hit is None or hit.work_mode is None:
        return None
    job.work_mode = hit.work_mode.value
    job.source_facts = {**facts, FACT_KEY: hit.fact()}
    return hit


# ------------------------------------------------------------ measurement


GOLDEN = Path(__file__).resolve().parents[2] / "fixtures" / "golden" / "job_enrichment"


def measure(cases: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Run the rule on golden cases. ``added``: fills where the golden value is set and agrees."""
    fired = correct = wrong = on_null = 0
    wrong_ids: list[str] = []
    for case in cases:
        posting = case["input"]
        hit = infer_work_mode(posting.get("locations") or [], posting.get("description") or "")
        if hit is None or hit.work_mode is None:
            continue
        fired += 1
        expected = case["expected"].get("work_mode")
        if expected is None:
            on_null += 1
            wrong_ids.append(f"{case['id']}: rule {hit.work_mode.value}, golden null")
        elif expected == hit.work_mode.value:
            correct += 1
        else:
            wrong += 1
            wrong_ids.append(f"{case['id']}: rule {hit.work_mode.value}, golden {expected}")
    return {
        "cases": len(cases),
        "fired": fired,
        "correct": correct,
        "wrong": wrong,
        "fired_where_golden_is_null": on_null,
        "golden_with_a_value": sum(1 for c in cases if c["expected"].get("work_mode")),
        "details": wrong_ids,
    }


async def apply(dry_run: bool = False) -> dict[str, Any]:
    """Fill ``work_mode`` on open jobs where it is NULL and the rule fires."""
    from sqlalchemy import select

    import app.models  # noqa: F401  (every table)
    from app.core.db import dispose_engine, session_scope
    from app.jobs.models import Job

    counts: Counter[str] = Counter()
    try:
        async with session_scope() as session:
            jobs = (
                await session.scalars(
                    select(Job).where(Job.work_mode.is_(None), Job.closed_at.is_(None))
                )
            ).all()
            counts["unknown_before"] = len(jobs)
            for job in jobs:
                hit = apply_to_job(job)
                if hit is None or hit.work_mode is None:
                    continue
                counts[hit.work_mode.value] += 1
            counts["filled"] = sum(counts[m.value] for m in WorkMode)
            if dry_run:
                await session.rollback()
    finally:
        await dispose_engine()
    return dict(counts)


def main(argv: Sequence[str]) -> None:
    command = argv[0] if argv else "measure"
    if command == "measure":
        data = json.loads((GOLDEN / "dataset.v1.json").read_text())
        print(json.dumps(measure(data["cases"]), indent=2))  # noqa: T201
    elif command == "apply":
        print(json.dumps(asyncio.run(apply(dry_run="--dry-run" in argv))))  # noqa: T201
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
