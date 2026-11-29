# ruff: noqa: T201  (a command-line tool: printing is its output)
"""Thin results (L2): where each kind of person loses jobs before the judge.

Not a test. Run from ``backend/`` on a session database with the real index::

    uv run python -m tests.matching.thin_l2 funnel  > before.json   # per person
    uv run python -m tests.matching.thin_l2 index                   # by country, function

``funnel`` runs stages 1 to 3 of the match funnel exactly as
``funnel.run_profile`` does (dealbreakers, B25/B47 location, retrieval, the
rerank and the per-company cap), for the 12 fixture people and a few invented
ones, and writes nothing. It costs one query embedding per person. For each
person it reports, in their function (role type):

* ``index``: open jobs in that function in a country they can work from;
* ``reachable``: of those, the ones the location rule lets through;
* ``retrieved``: in that function among the retrieved candidates;
* ``to_judge``: in that function among the top 30 sent to the judge.

So "no such jobs" shows as a small ``reachable``, and "lost in the funnel" as
a large ``reachable`` with a small ``to_judge``.
"""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from app.contracts import (
    PreferenceData,
    PreferenceKind,
    ProfileData,
    RoleType,
)
from app.core.db import dispose_engine, session_scope
from app.matching import dealbreakers as rules
from app.matching import funnel, reach
from app.matching.rerank import score_job, similarity_from_rank
from app.matching.sources import ServiceSources
from tests.matching.golden_v2 import SLUGS, person

# The function each fixture person works in.
FUNCTION = {
    "asha-rao": RoleType.ENGINEERING,
    "beatriz-santos": RoleType.OPERATIONS,
    "chidi-okafor": RoleType.CUSTOMER_SUCCESS,
    "emily-carter": RoleType.PRODUCT,
    "kabir-malhotra": RoleType.ENGINEERING,
    "lena-vogel": RoleType.DATA,
    "marcus-johnson": RoleType.SALES,
    "oliver-bennett": RoleType.ENGINEERING,
    "priya-nair": RoleType.DESIGN,
    "sneha-kulkarni": RoleType.ENGINEERING,
    "vikram-reddy": RoleType.ENGINEERING,
    "wei-tan": RoleType.MARKETING,
}

# Invented people for groups the fixtures do not cover (no rules beyond where they live).
INVENTED: list[dict[str, Any]] = [
    {
        "slug": "inv-product-bengaluru",
        "function": RoleType.PRODUCT,
        "headline": "Senior product manager, consumer fintech apps",
        "current_title": "Senior Product Manager",
        "location": "Bengaluru, India",
        "country": "IN",
        "seniority": "senior",
        "skills": ["Product strategy", "A/B testing", "SQL", "Roadmapping"],
    },
    {
        "slug": "inv-data-mumbai",
        "function": RoleType.DATA,
        "headline": "Data analyst, marketplace and growth analytics",
        "current_title": "Data Analyst",
        "location": "Mumbai, India",
        "country": "IN",
        "seniority": "mid",
        "skills": ["SQL", "Python", "Tableau", "Experimentation"],
    },
    {
        "slug": "inv-sales-london",
        "function": RoleType.SALES,
        "headline": "Account executive, mid-market SaaS",
        "current_title": "Account Executive",
        "location": "London, United Kingdom",
        "country": "GB",
        "seniority": "mid",
        "skills": ["Salesforce", "Negotiation", "Pipeline management"],
    },
    {
        "slug": "inv-cs-berlin",
        "function": RoleType.CUSTOMER_SUCCESS,
        "headline": "Customer success manager, B2B SaaS",
        "current_title": "Customer Success Manager",
        "location": "Berlin, Germany",
        "country": "DE",
        "seniority": "mid",
        "skills": ["Onboarding", "Renewals", "Gainsight", "German"],
    },
    {
        "slug": "inv-design-saopaulo",
        "function": RoleType.DESIGN,
        "headline": "Product designer, mobile banking",
        "current_title": "Product Designer",
        "location": "Sao Paulo, Brazil",
        "country": "BR",
        "seniority": "senior",
        "skills": ["Figma", "Design systems", "User research"],
    },
]


def _invented(spec: dict[str, Any]) -> tuple[ProfileData, list[PreferenceData]]:
    profile = ProfileData.model_validate(
        {
            "contact": {"full_name": spec["slug"]},
            "headline": spec["headline"],
            "current_title": spec["current_title"],
            "location": spec["location"],
            "country": spec["country"],
            "seniority": spec["seniority"],
            "skills": [{"name": s} for s in spec["skills"]],
        }
    )
    return profile, []


def people() -> list[tuple[str, RoleType, ProfileData, list[PreferenceData]]]:
    out = []
    for slug in SLUGS:
        profile, prefs = person(slug)
        out.append((slug, FUNCTION[slug], profile, prefs))
    for spec in INVENTED:
        profile, prefs = _invented(spec)
        out.append((spec["slug"], spec["function"], profile, prefs))
    return out


async def _funnel_one(
    session: Any,
    src: ServiceSources,
    function: RoleType,
    profile: ProfileData,
    prefs: list[PreferenceData],
) -> dict[str, Any]:
    dealbreakers = [p for p in prefs if p.kind is PreferenceKind.DEALBREAKER]
    compiled = rules.compile_dealbreakers(prefs, blocked_domains=[])
    place = reach.place_of(profile, prefs)
    reachable_filters = funnel.reach_filters(compiled.filters, place)
    in_function = reachable_filters.model_copy(
        update={"role_types": [function], "include_unknown": False}
    )
    index = await src.count_jobs(session, in_function)
    # The location rule per job, over every job of the function in those countries.
    hits_all = await src.search_jobs(session, query=None, filters=in_function, limit=5000)
    reachable = sum(not reach.check(place, h.job).blocks for h in hits_all)
    query = funnel.build_query(profile, prefs)
    hits = await src.search_jobs(
        session,
        query=query,
        filters=reachable_filters,
        limit=max(funnel.RETRIEVE_LIMIT, min(funnel.RETRIEVE_FETCH, 2 * funnel.RETRIEVE_LIMIT)),
    )
    clean = []
    for hit in hits:
        if rules.breaks_any(dealbreakers, hit.job) is not None:
            continue
        if reach.check(place, hit.job).blocks:
            continue
        clean.append(hit)
    clean = clean[: funnel.RETRIEVE_LIMIT]
    scored = []
    for rank, hit in enumerate(clean):
        similarity = (
            hit.vector_score
            if hit.vector_score is not None
            else similarity_from_rank(rank, len(clean))
        )
        result = score_job(similarity=similarity, profile=profile, preferences=prefs, job=hit.job)
        scored.append(
            funnel._Candidate(
                profile_id=uuid.UUID(int=0),
                profile=profile,
                preferences=prefs,
                job=hit.job,
                score=result.score,
                parts=result.parts,
                profile_hash="",
            )
        )
    scored.sort(key=lambda c: (-c.score, str(c.job.id)))
    top, _, _ = funnel.diversify(scored, funnel.RERANK_LIMIT)
    role = [c.job.role_type for c in top]
    return {
        "country": profile.country,
        "function": function.value,
        "index": index,
        "reachable": reachable,
        "retrieved": len(clean),
        "retrieved_in_function": sum(h.job.role_type is function for h in clean),
        "to_judge": len(top),
        "to_judge_in_function": sum(r is function for r in role),
        "to_judge_functions": dict(Counter(r.value if r else "unknown" for r in role)),
    }


async def run_funnel() -> None:
    src = ServiceSources()
    out: dict[str, Any] = {"at": datetime.now(UTC).isoformat(), "people": {}}
    async with session_scope() as session:
        for slug, function, profile, prefs in people():
            out["people"][slug] = await _funnel_one(session, src, function, profile, prefs)
            row = out["people"][slug]
            print(
                f"{slug:24} {row['country']} {row['function']:16} index {row['index']:5}"
                f" reachable {row['reachable']:5} retrieved {row['retrieved_in_function']:3}"
                f"/{row['retrieved']:3} to_judge {row['to_judge_in_function']:2}/{row['to_judge']}",
                file=sys.stderr,
            )
        await session.rollback()
    await dispose_engine()
    print(json.dumps(out, indent=1))


async def run_index() -> None:
    async with session_scope() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT coalesce(c, '??') AS country, coalesce(role_type, 'unknown') AS fn,"
                    " count(*) FROM jobs LEFT JOIN LATERAL unnest(country_codes) AS c ON true"
                    " WHERE closed_at IS NULL AND duplicate_of IS NULL"
                    " GROUP BY 1, 2 ORDER BY 1, 2"
                )
            )
        ).all()
        total = await session.scalar(
            text("SELECT count(*) FROM jobs WHERE closed_at IS NULL AND duplicate_of IS NULL")
        )
    await dispose_engine()
    table: dict[str, dict[str, int]] = {}
    for country, fn, n in rows:
        table.setdefault(country, {})[fn] = n
    print(json.dumps({"open_jobs": total, "by_country_function": table}, indent=1))


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "funnel"
    asyncio.run({"funnel": run_funnel, "index": run_index}[command]())


if __name__ == "__main__":
    main()
