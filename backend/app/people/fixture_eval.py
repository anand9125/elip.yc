"""Measure the resume parser on the fixture resumes, field by field.

    uv run python -m app.people.fixture_eval --tier fast
    uv run python -m app.people.fixture_eval --tier smart --only asha-rao

Makes real calls when ``LLM_PROVIDER`` is ``openai``. Prints a per-field
accuracy table and every value the parser produced that the expected profile
does not have (a possible invention), then the cost from ``llm_calls``.
This is a measuring tool for the P1-S3 report until the ``resume_parsing``
eval suite (P1-S4) is joined to the real target.
"""

# ruff: noqa: T201  (a command-line tool: it prints its report)
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.contracts import ProfileData
from app.core.db import dispose_engine, session_scope
from app.llm.models import LlmCall
from app.llm.types import ModelTier
from app.people.extract import extract_resume
from app.people.grounding import GroundingDrop, normalise
from app.people.parsing import PURPOSE, parse_resume

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


@dataclass
class Tally:
    right: int = 0
    total: int = 0

    def add(self, ok: bool) -> None:
        self.total += 1
        self.right += int(ok)

    def pct(self) -> str:
        return f"{100 * self.right / self.total:5.1f}%" if self.total else "   n/a"


@dataclass
class Score:
    fields: dict[str, Tally] = field(default_factory=lambda: defaultdict(Tally))
    inventions: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return normalise(a) == normalise(b)
    return bool(a == b)


def score_profile(slug: str, got: ProfileData, want: ProfileData, score: Score) -> None:
    f = score.fields
    for name in ("full_name", "email", "phone"):
        f[f"contact.{name}"].add(_eq(getattr(got.contact, name), getattr(want.contact, name)))
    f["contact.links"].add(
        sorted(map(normalise, got.contact.links)) == sorted(map(normalise, want.contact.links))
    )
    for name in (
        "headline",
        "summary",
        "seniority",
        "current_title",
        "current_company",
        "location",
        "country",
        "work_authorization",
    ):
        ok = _eq(getattr(got, name), getattr(want, name))
        f[name].add(ok)
        if not ok:
            score.mismatches.append(
                f"{slug}: {name} got {getattr(got, name)!r}, expected {getattr(want, name)!r}"
            )
    gy, wy = got.years_experience, want.years_experience
    f["years_experience (±1)"].add(
        (gy is None and wy is None) or (gy is not None and wy is not None and abs(gy - wy) <= 1)
    )

    # Experiences: matched on company and title.
    wanted = {(normalise(e.company), normalise(e.title)): e for e in want.experiences}
    gotten = {(normalise(e.company), normalise(e.title)): e for e in got.experiences}
    for key in wanted:
        f["experience found (recall)"].add(key in gotten)
    for key, exp in gotten.items():
        ok = key in wanted
        f["experience correct (precision)"].add(ok)
        if not ok:
            score.inventions.append(f"{slug}: experience {exp.title} at {exp.company}")
            continue
        exp_want = wanted[key]
        for name in ("start_date", "end_date", "is_current", "location"):
            mine, theirs = getattr(exp, name), getattr(exp_want, name)
            f[f"experience.{name}"].add(_eq(mine, theirs))
            if name in ("start_date", "end_date") and mine is not None and mine != theirs:
                score.inventions.append(f"{slug}: {key} {name} {mine} (expected {theirs})")
        f["experience.bullets (count)"].add(len(exp.bullets) == len(exp_want.bullets))

    wanted_edu = {normalise(e.institution): e for e in want.education}
    gotten_edu = {normalise(e.institution): e for e in got.education}
    for school in wanted_edu:
        f["education found (recall)"].add(school in gotten_edu)
    for school, edu in gotten_edu.items():
        ok = school in wanted_edu
        f["education correct (precision)"].add(ok)
        if not ok:
            score.inventions.append(f"{slug}: school {edu.institution}")
            continue
        for name in ("degree", "field", "start_year", "end_year"):
            mine, theirs = getattr(edu, name), getattr(wanted_edu[school], name)
            f[f"education.{name}"].add(_eq(mine, theirs))
            if name == "degree" and mine is not None and not _eq(mine, theirs):
                score.inventions.append(f"{slug}: degree {mine!r} (expected {theirs!r})")
            if name.endswith("year") and mine is not None and mine != theirs:
                score.inventions.append(f"{slug}: {school} {name} {mine} (expected {theirs})")

    want_skills = {normalise(s.name): s for s in want.skills}
    got_skills = {normalise(s.name): s for s in got.skills}
    for skill in want_skills:
        f["skills (recall)"].add(skill in got_skills)
    for skill in got_skills:
        f["skills (precision)"].add(skill in want_skills)
        if skill in want_skills:
            f["skills.years"].add(got_skills[skill].years == want_skills[skill].years)


async def _cost_since(started: datetime) -> tuple[int, float]:
    async with session_scope() as session:
        row = (
            await session.execute(
                select(func.count(), func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(
                    LlmCall.purpose == PURPOSE, LlmCall.created_at >= started
                )
            )
        ).one()
    return int(row[0]), float(row[1] or 0)


async def run(tier: str, only: list[str], extra: list[Path]) -> int:
    index = json.loads((FIXTURES / "resumes" / "index.json").read_text())
    started = datetime.now().astimezone() - timedelta(seconds=1)
    score = Score()
    drops_total: list[tuple[str, GroundingDrop]] = []
    failures = 0
    clock = time.monotonic()
    for entry in index:
        slug = entry["slug"]
        if only and slug not in only:
            continue
        path = FIXTURES / entry["resume_file"]
        want = ProfileData.model_validate_json((FIXTURES / entry["profile_file"]).read_text())
        text = extract_resume(path.read_bytes(), path.name).text
        try:
            result = await parse_resume(text, model=ModelTier(tier))
        except Exception as exc:
            failures += 1
            print(f"FAIL {slug}: {type(exc).__name__}: {exc}")
            continue
        score_profile(slug, result.profile, want, score)
        drops_total.extend((slug, d) for d in result.drops)
        print(
            f"ok   {slug:16} experiences={len(result.profile.experiences)} "
            f"education={len(result.profile.education)} skills={len(result.profile.skills)} "
            f"dropped={len(result.drops)}"
        )

    for path in extra:
        text = extract_resume(path.read_bytes(), path.name).text
        result = await parse_resume(text, model=ModelTier(tier))
        print(f"\n--- {path.name}")
        print(result.profile.model_dump_json(indent=2, exclude={"contact"}))
        for drop in result.drops:
            print(f"  dropped {drop.field}: {drop.value!r} ({drop.reason})")

    elapsed = time.monotonic() - clock
    if score.fields:
        print(f"\nField accuracy, tier={tier}\n")
        print(f"{'field':34} {'right':>6} {'total':>6} {'accuracy':>9}")
        for name, tally in score.fields.items():
            print(f"{name:34} {tally.right:6} {tally.total:6} {tally.pct():>9}")
        print(f"\nProfile-level fields that differ ({len(score.mismatches)}):")
        for line in score.mismatches:
            print(f"  {line[:160]}")
        print(f"\nValues not in the expected profiles ({len(score.inventions)}):")
        for line in score.inventions:
            print(f"  {line}")
        print(f"\nDropped by the grounding check ({len(drops_total)}):")
        for who, drop in drops_total:
            print(f"  {who}: {drop.field} = {drop.value[:80]!r}: {drop.reason}")
    calls, cost = await _cost_since(started)
    print(f"\nfailures={failures} calls={calls} cost_usd={cost:.4f} seconds={elapsed:.1f}")
    await dispose_engine()
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", choices=["fast", "smart"], default="fast")
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("--extra", nargs="*", type=Path, default=[], help="more resume files")
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.tier, args.only, args.extra)))


if __name__ == "__main__":
    main()
