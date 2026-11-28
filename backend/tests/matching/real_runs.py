# ruff: noqa: T201  (a command-line measurement script: printing is its output)
"""Real runs of the funnel on the seeded fixtures, with real `smart`-tier judge calls.

Not part of the test suite (no ``test_`` prefix): it spends money. Run from
``backend/`` against this session's seeded database::

    uv run python -m tests.matching.real_runs run [slug ...]       # profiles -> jobs
    uv run python -m tests.matching.real_runs jobs N               # N jobs -> people
    uv run python -m tests.matching.real_runs check                # acceptance checks
    uv run python -m tests.matching.real_runs show slug [slug ...] # print kept matches

Since P1-S8 the jobs and people come through the real ``jobs.service`` and
``people.service`` (the real index); ``--fixtures`` uses the fixture sources.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select, text

import app.models  # noqa: F401  (every table, so foreign keys resolve)
from app.contracts import MatchStatus, MatchTrigger, PreferenceKind
from app.core.db import dispose_engine, session_scope
from app.matching import dealbreakers as rules
from app.matching import funnel, grounding, reach, service
from app.matching.judge import PURPOSE
from app.matching.sources import get_sources, set_sources
from app.matching.store import read_extra_counts
from tests.matching.fixture_sources import FixtureSources

INDEX = json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures" / "resumes" / "index.json").read_text()
)
SLUGS = {e["slug"]: e["email"] for e in INDEX}
FORCE = False  # --force: run even when the inputs are unchanged (judge cache still applies)


async def _pid(session: Any, slug: str) -> Any:
    from app.core.auth_models import User
    from app.people.models import Profile

    return await session.scalar(
        select(Profile.id).join(User, User.id == Profile.user_id).where(User.email == SLUGS[slug])
    )


async def _judge_stats(session: Any) -> tuple[int, Decimal]:
    row = (
        await session.execute(
            text("SELECT count(*), coalesce(sum(cost_usd), 0) FROM llm_calls WHERE purpose = :p"),
            {"p": PURPOSE},
        )
    ).one()
    return int(row[0]), Decimal(row[1])


async def run(slugs: list[str]) -> None:
    rows = []
    for slug in slugs or list(SLUGS):
        async with session_scope() as session:
            pid = await _pid(session, slug)
            calls_before, _ = await _judge_stats(session)
        started = time.monotonic()
        async with session_scope() as session:
            result = await funnel.run_profile(
                session, pid, MatchTrigger.ON_DEMAND, funnel.RunOptions(force=FORCE)
            )
        async with session_scope() as session:
            calls_after, _ = await _judge_stats(session)
        c = result.counts
        async with session_scope() as session:
            from app.matching.models import MatchRun

            run_row = await session.get(MatchRun, result.run_id)
            extra = read_extra_counts(run_row) if run_row else {}
        row = {
            "profile": slug,
            "skipped": result.skipped,
            **c.model_dump(),
            **extra,
            "judge_calls_made": calls_after - calls_before,
            "seconds": round(time.monotonic() - started, 1),
            "cost_usd": round(result.cost_usd, 4),
        }
        rows.append(row)
        print(json.dumps(row), flush=True)
    async with session_scope() as session:
        print("judge totals (calls, usd):", await _judge_stats(session))


async def jobs(n: int) -> None:
    from app.jobs.models import Job

    async with session_scope() as session:
        ids = (
            await session.scalars(
                select(Job.id)
                .where(Job.role_type.in_(["engineering", "design", "sales", "data"]))
                .order_by(Job.role_type, Job.id)
                .limit(200)
            )
        ).all()
    async with session_scope() as session:
        kept_jobs = (
            await session.scalars(
                text("SELECT DISTINCT job_id FROM matches WHERE status = 'kept' ORDER BY job_id")
            )
        ).all()
    # Jobs someone was kept for on the profile side first, then a spread of others.
    picked = list(kept_jobs)[:n]
    picked += [i for i in ids[:: max(1, len(ids) // n)] if i not in picked][: n - len(picked)]
    for job_id in picked:
        started = time.monotonic()
        async with session_scope() as session:
            job = await get_sources().get_job(session, job_id)
            result = await service.run_for_job(session, job_id, MatchTrigger.ON_DEMAND)
        kept = [m for m in result.matches if m.status is MatchStatus.KEPT]
        async with session_scope() as session:
            names = {}
            for m in kept:
                p = await get_sources().get_profile(session, m.profile_id)
                names[m.profile_id] = p.contact.full_name
        print(
            json.dumps(
                {
                    "job": f"{job.title} @ {job.company.name}",
                    **result.counts.model_dump(),
                    "seconds": round(time.monotonic() - started, 1),
                    "cost_usd": round(result.cost_usd, 4),
                    "shortlist": [
                        f"{names[m.profile_id]} ({m.label}, {m.score:.3f}): {m.headline_reason}"
                        for m in kept
                    ],
                }
            ),
            flush=True,
        )


async def check() -> None:
    """Acceptance 3 and 5: no kept match breaks a dealbreaker; every reason and gap grounded."""
    src = get_sources()
    broken = ungrounded = kept_total = stored_total = far = crowded = 0
    async with session_scope() as session:
        for slug in SLUGS:
            pid = await _pid(session, slug)
            prefs = await src.list_active_preferences(session, pid)
            profile = await src.get_profile(session, pid)
            matches = await service.list_matches(session, pid, limit=200)
            jobs_by_id = {j.id: j for j in await src.get_jobs(session, [m.job_id for m in matches])}
            for m in matches:
                stored_total += 1
                job = jobs_by_id[m.job_id]
                problems = grounding.check_stored(m.reasons, m.gaps, profile, prefs, job)
                if problems:
                    ungrounded += 1
                    print("UNGROUNDED", slug, job.title, problems)
                if m.status is not MatchStatus.KEPT:
                    continue
                kept_total += 1
                where = reach.check_pair(profile, prefs, job)
                if where.blocks:
                    far += 1
                    print("B25", slug, job.title, where.reason)
                for pref in prefs:
                    if (
                        pref.kind is PreferenceKind.DEALBREAKER
                        and rules.evaluate(pref, job) is rules.Outcome.BREAKS
                    ):
                        broken += 1
                        print("BREAKS", slug, job.title, pref.statement)
            per_company = Counter(
                jobs_by_id[m.job_id].company.name for m in matches if m.status is MatchStatus.KEPT
            )
            for name, n in per_company.items():
                if n > 2:
                    crowded += 1
                    print("COMPANY", slug, name, n)
    print(
        json.dumps(
            {
                "kept_that_break_b25": far,
                "companies_over_two_in_a_kept_list": crowded,
                "stored_matches": stored_total,
                "kept_matches": kept_total,
                "kept_that_break_a_dealbreaker": broken,
                "matches_failing_grounding": ungrounded,
            }
        )
    )


async def show(slugs: list[str]) -> None:
    src = get_sources()
    async with session_scope() as session:
        for slug in slugs:
            pid = await _pid(session, slug)
            profile = await src.get_profile(session, pid)
            prefs = await src.list_active_preferences(session, pid)
            print(f"\n=== {slug}: {profile.headline} ({profile.location})")
            for p in prefs:
                print(f"   [{p.kind.value}] {p.statement}")
            for status in (MatchStatus.KEPT, MatchStatus.RULED_OUT):
                matches = await service.list_matches(session, pid, status=status, limit=200)
                jobs_by_id = {
                    j.id: j for j in await src.get_jobs(session, [m.job_id for m in matches])
                }
                print(f"-- {status.value}: {len(matches)}")
                for m in matches:
                    j = jobs_by_id[m.job_id]
                    where = ", ".join(j.locations)[:40]
                    tag = m.label.value if m.label else (m.ruled_out_reason or "")[:70]
                    print(f"  * {j.title} @ {j.company.name} [{where}; {j.work_mode}] -> {tag}")
                    if status is MatchStatus.KEPT:
                        print(f"      {m.headline_reason}")
                        for r in m.reasons:
                            print(f"      + {r}")
                        for g in m.gaps:
                            print(f"      - {g}")
                        for t in m.to_check:
                            print(f"      ? {t}")


async def main() -> None:
    global FORCE
    argv = sys.argv[1:]
    if "--force" in argv:
        argv.remove("--force")
        FORCE = True
    if "--fixtures" in argv:
        argv.remove("--fixtures")
        set_sources(FixtureSources())
    command, *args = argv or ["run"]
    try:
        if command == "run":
            await run(args)
        elif command == "jobs":
            await jobs(int(args[0]) if args else 3)
        elif command == "check":
            await check()
        elif command == "show":
            await show(args)
        else:
            raise SystemExit(__doc__)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
