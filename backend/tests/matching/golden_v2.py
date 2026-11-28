# ruff: noqa: T201  (a command-line tool: printing is its output)
"""Build the ``match`` golden set v2 from what the funnel really retrieves.

Not a test (no ``test_`` prefix). Run from ``backend/`` on this session's
database (the real index)::

    uv run python -m tests.matching.golden_v2 pool      # candidate pairs -> scratch pool.json
    uv run python -m tests.matching.golden_v2 render    # pool.json -> pairs.md for labellers
    uv run python -m tests.matching.golden_v2 build     # pool.json + labels -> dataset.v2.json
    uv run python -m tests.matching.golden_v2 recall    # recall of labelled positives

``pool`` uses the person's fixture profile and rules, retrieval through
``jobs.service.search`` (real OpenAI query vectors, a few hundredths of a
cent), and the rerank. It picks, per person, the top of the new funnel, a
few from lower down, the P1-S7 hard cases, and location hard cases from the
old (country-blind) retrieval: on site elsewhere, unknown work mode in the
person's city, in another city of their country and in another country, and
remote jobs that hire elsewhere or do not say.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import sys
import uuid
from pathlib import Path
from typing import Any

from app.contracts import JobData, JobRecord, JobSearchFilters, PreferenceData, ProfileData
from app.core.db import dispose_engine, session_scope
from app.jobs import service as jobs
from app.matching import dealbreakers as rules
from app.matching import funnel, reach
from app.matching.rerank import score_job, similarity_from_rank

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
GOLDEN = FIXTURES / "golden" / "match"
WORK = Path(os.environ.get("GOLDEN_WORK", "/tmp/golden_v2"))
SLUGS = [e["slug"] for e in json.loads((FIXTURES / "resumes" / "index.json").read_text())]
# P1-S7's named cases for Asha (report, "My honest read of the 17 kept").
HARD_COMPANIES = {"asha-rao": ["Wolt", "Druva", "Deliveroo", "GitLab", "Freenome", "Okta"]}


def person(slug: str) -> tuple[ProfileData, list[PreferenceData]]:
    profile = ProfileData.model_validate_json(
        (FIXTURES / "resumes" / f"{slug}.profile.json").read_text()
    )
    raw = json.loads((FIXTURES / "preferences" / f"{slug}.json").read_text())
    prefs = raw.get("preferences", raw) if isinstance(raw, dict) else raw
    return profile, [PreferenceData.model_validate(p) for p in prefs]


def snapshot(job: JobRecord) -> dict[str, Any]:
    """The job's fields as ``JobData``, so the case does not change when the index does."""
    data = JobData.model_validate(job.model_dump(include=set(JobData.model_fields)))
    return data.model_dump(mode="json")


def _ranked(profile: ProfileData, prefs: list[PreferenceData], hits: list[Any]) -> list[Any]:
    scored = []
    for rank, hit in enumerate(hits):
        sim = (
            hit.vector_score
            if hit.vector_score is not None
            else similarity_from_rank(rank, len(hits))
        )
        s = score_job(similarity=sim, profile=profile, preferences=prefs, job=hit.job)
        scored.append((s.score, hit.job))
    scored.sort(key=lambda t: (-t[0], str(t[1].id)))
    return [j for _, j in scored]


async def pool_for(slug: str, rng: random.Random) -> list[dict[str, Any]]:
    profile, prefs = person(slug)
    place = reach.place_of(profile, prefs)
    compiled = rules.compile_dealbreakers(prefs).filters
    query = funnel.build_query(profile, prefs)
    picked: dict[str, tuple[JobRecord, str]] = {}

    def take(job: JobRecord, why: str) -> None:
        if str(job.id) not in picked:
            picked[str(job.id)] = (job, why)

    async with session_scope() as session:
        old = await jobs.search(session, query=query, filters=compiled, limit=200)
        wide = await jobs.search(session, query=query, filters=compiled, limit=500)
        reachable = funnel.reach_filters(compiled, place)
        new = await jobs.search(session, query=query, filters=reachable, limit=500)
        # Positives can sit below the search's top 500: also look by title words.
        title = profile.current_title or profile.headline or ""
        by_title = await jobs.search(session, query=title, filters=reachable, limit=200)
        unfiltered = await jobs.search(session, query=query, filters=JobSearchFilters(), limit=200)
    new_ok = [h for h in new if not reach.check(place, h.job).blocks]
    ranked_new = _ranked(profile, prefs, new_ok)
    for job in ranked_new[:6]:
        take(job, "new-top")
    for job in rng.sample(ranked_new[6:40], k=min(3, len(ranked_new[6:40]))):
        take(job, "new-lower")
    title_ok = [h.job for h in by_title if not reach.check(place, h.job).blocks]
    for job in _ranked(profile, prefs, [h for h in by_title if h.job in title_ok])[:2]:
        take(job, "title-search")
    ranked_old = _ranked(profile, prefs, old)
    for job in ranked_old[:3]:
        take(job, "old-top")

    buckets: dict[str, list[JobRecord]] = {}
    for hit in [*wide, *new]:
        job = hit.job
        r = reach.check(place, job)
        mode = job.work_mode
        if r.reach is reach.Reach.NO and mode is not None and mode.value != "remote":
            key = "loc-onsite-hybrid-elsewhere"
        elif r.reach is reach.Reach.NO and mode is not None:
            key = "loc-remote-elsewhere"
        elif r.reach is reach.Reach.NO:
            key = "loc-unknown-other-country"
        elif r.reach is reach.Reach.UNLIKELY:
            key = "loc-unknown-other-city"
        elif mode is None and r.same_city:
            key = "loc-unknown-own-city"
        elif r.reach is reach.Reach.UNCLEAR and mode is not None and mode.value == "remote":
            key = "loc-remote-unstated"
        else:
            continue
        buckets.setdefault(key, []).append(job)
    for key, found in sorted(buckets.items()):
        ordered = _ranked(profile, prefs, [h for h in wide + new if h.job in found])
        for job in ordered[:1]:
            take(job, key)
    for hit in unfiltered:
        hit_rule = rules.breaks_any(prefs, hit.job)
        if hit_rule is not None:
            take(hit.job, "dealbreaker")
            break
    for name in HARD_COMPANIES.get(slug, []):
        for hit in [*wide, *old]:
            if hit.job.company.name.lower().startswith(name.lower()):
                take(hit.job, f"p1s7-{name.lower()}")
                break
    out = []
    for job_id, (job, why) in picked.items():
        r = reach.check(place, job)
        out.append(
            {
                "id": f"{slug}--{job_id[:8]}",
                "slug": slug,
                "why_picked": why,
                "reach": r.reach.value,
                "job": snapshot(job),
                "in_old_200": any(h.job.id == job.id for h in old),
            }
        )
    return out


async def pool() -> None:
    rng = random.Random(8)
    WORK.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240
    everything = []
    try:
        for slug in SLUGS:
            got = await pool_for(slug, rng)
            print(slug, len(got), sorted({g["why_picked"] for g in got}))
            everything.extend(got)
    finally:
        await dispose_engine()
    (WORK / "pool.json").write_text(json.dumps(everything, indent=1))
    print("pairs:", len(everything))


def _render_person(slug: str) -> str:
    profile, prefs = person(slug)
    lines = [
        f"### Person {slug}: {profile.headline}",
        f"Lives in: {profile.location} ({profile.country}). Seniority: {profile.seniority}. "
        f"Years: {profile.years_experience}. Current: {profile.current_title} at "
        f"{profile.current_company}. Work authorisation: {profile.work_authorization}.",
        "Summary: " + (profile.summary or ""),
        "Experience: "
        + " | ".join(
            f"{e.title} @ {e.company} ({e.start_date}–{e.end_date or 'now'})"
            for e in profile.experiences
        ),
        "Skills: " + ", ".join(s.name for s in profile.skills),
        "Rules:",
    ]
    for p in prefs:
        lines.append(
            f'  - [{p.kind.value}] {p.dimension.value} {p.operator.value} {p.value}: "{p.statement}"'
        )
    return "\n".join(lines)


def render() -> None:
    cases = json.loads((WORK / "pool.json").read_text())
    out = []
    for slug in SLUGS:
        out.append(_render_person(slug))
        for c in [c for c in cases if c["slug"] == slug]:
            j = c["job"]
            sal = (
                f"{j['salary_currency']} {j['salary_min']}–{j['salary_max']}"
                if j["salary_min"] or j["salary_max"]
                else "not stated"
            )
            out.append(
                f"\n#### CASE {c['id']}\n"
                f"Title: {j['title']} | Company: {j['company']['name']} "
                f"(industry {j['industry'] or j['company']['industry']}, size {j['company']['size']})\n"
                f"Locations: {j['locations']} | Countries: {j['country_codes']} | "
                f"Work mode: {j['work_mode'] or 'not stated'} | Seniority: {j['seniority']} | "
                f"Role type: {j['role_type']} | Salary: {sal}\n"
                f"Posting (cut at 3500 chars):\n{j['description'][:3500]}\n"
            )
        out.append("\n---\n")
    (WORK / "pairs.md").write_text("\n".join(out))
    print("wrote", WORK / "pairs.md", len(cases), "cases")


# Disagreements between the two blind passes, resolved against GUIDE.md (v2).
# Keyed by position in the rendered file (ids from the pool repeated; v2 ids are unique).
RESOLVED: dict[int, tuple[str, str]] = {
    1: (
        "stretch",
        "The posting requires 5+ years of Java, a core skill the profile does not show.",
    ),
    2: (
        "fit",
        "Build and release tooling rather than core backend, and a 5001+ company against her mid-size preference.",
    ),
    49: (
        "stretch",
        "Same function and the level is open, but the core skills (Go, Linux systems) are missing; not a different profession, so kept as a stretch.",
    ),
    73: (
        "fit",
        "Austin is listed and the PM craft matches, but deep database and developer-platform depth is a real gap.",
    ),
    83: (
        "stretch",
        "Asks for 5+ years of developer-tools or infrastructure PM, a core requirement she lacks.",
    ),
    101: (
        "fit",
        "His own city and his kind of deal, but 8+ years asked, a territory outside Chicago named in the text, and a very large employer.",
    ),
    104: (
        "stretch",
        "A business-analytics data scientist role: a neighbouring function to his hands-on ML engineering, a step down and not climate.",
    ),
    118: (
        "fit",
        "A data role she wants, with SQL and dashboards she has; the support domain and where it hires are the gaps.",
    ),
    145: (
        "fit",
        "Entry-level customer success she can do, remote worldwide, but a technical open-source domain new to her background.",
    ),
}
_RANK = ["strong_fit", "fit", "stretch", "ruled_out"]


def _labels(name: str) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for part in ("1", "2")
        for line in (WORK / f"labels_{name}{part}.jsonl").read_text().splitlines()
        if line.strip()
    ]


def build() -> None:
    pool = json.loads((WORK / "pool.json").read_text())
    order = [c for slug in SLUGS for c in pool if c["slug"] == slug]
    first, second = _labels("A"), _labels("B")
    assert len(order) == len(first) == len(second)
    cases = []
    agree_label = agree_status = 0
    for i, (case, a, b) in enumerate(zip(order, first, second, strict=True)):
        assert a["id"] == b["id"] == case["id"]
        profile, prefs = person(case["slug"])
        job = JobData.model_validate(case["job"])
        agree_label += a["label"] == b["label"]
        agree_status += (a["label"] == "ruled_out") == (b["label"] == "ruled_out")
        if a["label"] == b["label"]:
            label, reason = a["label"], a["reason"]
        else:
            label, reason = RESOLVED[i]
        hit = rules.breaks_any(prefs, job)
        broken = label == "ruled_out" and hit is not None
        where = reach.check(reach.place_of(profile, prefs), job)
        location = (
            label == "ruled_out"
            and not broken
            and (where.blocks or bool(a.get("location_rule") or b.get("location_rule")))
        )
        borderline = a["label"] != b["label"] or not (a.get("confident") and b.get("confident"))
        tail = case["job"]["url"] or case["job"]["external_id"] or str(i)
        suffix = re.sub(r"[^a-z0-9]+", "-", tail.lower()).strip("-")[-24:]
        tags = [case["slug"], case["why_picked"]]
        if label in ("strong_fit", "fit"):
            tags.append("positive")
        if broken:
            tags.append("dealbreaker")
        if location:
            tags.append("location")
        cases.append(
            {
                "id": f"{case['slug']}--{suffix}",
                "tags": tags,
                "input": {
                    "profile": profile.model_dump(mode="json"),
                    "preferences": [p.model_dump(mode="json") for p in prefs],
                    "job": case["job"],
                },
                "expected": {
                    "status": "ruled_out" if label == "ruled_out" else "kept",
                    "label": label,
                    "dealbreaker_broken": broken,
                    "dealbreaker": hit[1].statement if broken and hit else None,
                    "location_rule": location,
                    "reason": reason,
                    "difficulty": "borderline" if borderline else "clear",
                    "to_check": a.get("to_check") or [],
                },
            }
        )
    ids = [c["id"] for c in cases]
    assert len(set(ids)) == len(ids), "case ids must be unique"
    data = {
        "suite": "match",
        "version": "v2",
        "created": "2026-11-28",
        "guide": "GUIDE.md",
        "agreement": {
            "pairs": len(cases),
            "label_agreement": agree_label,
            "status_agreement": agree_status,
        },
        "cases": cases,
    }
    (GOLDEN / "dataset.v2.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    from collections import Counter

    print(Counter(c["expected"]["label"] for c in cases))
    print("dealbreaker", sum(c["expected"]["dealbreaker_broken"] for c in cases))
    print("location", sum(c["expected"]["location_rule"] for c in cases))
    print("borderline", sum(c["expected"]["difficulty"] == "borderline" for c in cases))
    print("agreement", agree_label, agree_status, len(cases))


def _scored(
    profile: ProfileData, prefs: list[PreferenceData], hits: list[Any], legacy: bool
) -> list[Any]:
    from app.matching.rerank import combine, place_fit

    out = []
    for rank, h in enumerate(hits):
        sim = (
            h.vector_score if h.vector_score is not None else similarity_from_rank(rank, len(hits))
        )
        s = score_job(similarity=sim, profile=profile, preferences=prefs, job=h.job)
        if legacy:  # the P1-S7 place score: country only
            s = combine({**s.parts, "place": place_fit(profile.country, h.job)})
        out.append(
            funnel._Candidate(
                profile_id=uuid.uuid4(), profile=profile, preferences=[], job=h.job, score=s.score
            )
        )
    out.sort(key=lambda c: (-c.score, str(c.job.id)))
    return out


async def recall() -> None:
    """Recall of the v2 positives (strong_fit and fit) at retrieval 200 and rerank 30.

    ``before`` is the P1-S7 engine: dealbreaker filters only, 200 retrieved,
    the old country-only place score, no per-company cap. ``after`` is this
    engine: the B25 country filter and city check, 200 kept of 400 fetched,
    the reach place score, near-duplicates collapsed and 3 per company.
    """
    data = json.loads((GOLDEN / "dataset.v2.json").read_text())
    positives: dict[str, set[str]] = {}
    for c in data["cases"]:
        if "positive" in c["tags"]:
            positives.setdefault(c["tags"][0], set()).add(c["input"]["job"]["url"])
    totals = dict.fromkeys(("pos", "b200", "b30", "a200", "a30"), 0)
    rows = []
    try:
        for slug, urls in positives.items():
            profile, prefs = person(slug)
            place = reach.place_of(profile, prefs)
            compiled = rules.compile_dealbreakers(prefs).filters
            query = funnel.build_query(profile, prefs)
            async with session_scope() as session:
                old = await jobs.search(session, query=query, filters=compiled, limit=200)
                new = await jobs.search(
                    session,
                    query=query,
                    filters=funnel.reach_filters(compiled, place),
                    limit=funnel.RETRIEVE_FETCH,
                )
            new = [h for h in new if not reach.check(place, h.job).blocks][:200]

            b30 = [c.job.url for c in _scored(profile, prefs, old, True)[:30]]
            a30 = [c.job.url for c in funnel.diversify(_scored(profile, prefs, new, False), 30)[0]]
            row = {
                "person": slug,
                "positives": len(urls),
                "before_200": len(urls & {h.job.url for h in old}),
                "before_30": len(urls & set(b30)),
                "after_200": len(urls & {h.job.url for h in new}),
                "after_30": len(urls & set(a30)),
            }
            rows.append(row)
            print(json.dumps(row))
            for k, v in zip(totals, list(row.values())[1:], strict=True):
                totals[k] += v
    finally:
        await dispose_engine()
    p = totals["pos"]
    print(
        json.dumps(
            {
                "positives": p,
                "recall_before_200": round(totals["b200"] / p, 3),
                "recall_before_30": round(totals["b30"] / p, 3),
                "recall_after_200": round(totals["a200"] / p, 3),
                "recall_after_30": round(totals["a30"] / p, 3),
            }
        )
    )


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "pool"
    if command == "pool":
        asyncio.run(pool())
    elif command == "render":
        render()
    elif command == "build":
        build()
    elif command == "recall":
        asyncio.run(recall())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
