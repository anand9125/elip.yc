"""The match funnel, in both directions.

Person -> jobs (:func:`run_profile`):

1. Hard filter: active dealbreakers and employer blocks compiled to
   ``JobSearchFilters``; open jobs only. For each dealbreaker a few
   otherwise-relevant jobs it removed are stored as ``ruled_out``.
2. Retrieval: one query from the profile and soft preferences, through
   ``jobs.service.search``, about 200 jobs.
3. Rerank: a cheap explainable score (:mod:`app.matching.rerank`), about 30.
4. Judge: :func:`app.matching.judge.judge_pair_detailed`, bounded concurrency,
   cached by (``judged_profile_hash``, ``judged_job_hash``).
5. Store: matches, ``match_history`` and the ``match_runs`` row.

Job -> people (:func:`run_job`) is the same funnel with the job as the
subject, profiles from ``people.service.search_profiles`` and each person's
own dealbreakers as the hard filter.

A run whose inputs (subject, rules, candidate set, engine and prompt version)
hash the same as the last completed run is skipped.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import (
    CompanyProfileView,
    FunnelCounts,
    JobRecord,
    JobSearchFilters,
    JudgeVerdict,
    MatchData,
    MatchRecord,
    MatchRunResult,
    MatchStatus,
    MatchSubjectKind,
    MatchTrigger,
    PreferenceData,
    PreferenceDimension,
    PreferenceKind,
    PreferenceOperator,
    PreferenceRecord,
    ProfileData,
    ProfileSearchFilters,
    content_hash,
)
from app.matching import dealbreakers as rules
from app.matching import reach, store
from app.matching.judge import PROMPT_VERSION, judge_pair_detailed
from app.matching.models import Match, MatchRun
from app.matching.rerank import score_job, similarity_from_rank
from app.matching.sources import MatchSources, get_sources

logger = logging.getLogger(__name__)

ENGINE_VERSION = "match-engine.v2"
RETRIEVE_LIMIT = 200
# Retrieval asks for more than it keeps: after the country filter (B25) the
# per-job city check still drops some, and the 200 kept should all be takeable.
RETRIEVE_FETCH = 400
RERANK_PER_COMPANY = 3  # at most this many of one company are judged in a run
KEPT_PER_COMPANY = 2  # at most this many of one company in a person's kept list
RERANK_LIMIT = 30
RULED_OUT_SAMPLE_PER_RULE = 3
RULED_OUT_SEARCH_LIMIT = 100
JUDGE_CONCURRENCY = 10  # was 6 (P1-S8: shorter runs; see the report)
QUERY_SKILLS = 10

Progress = Callable[[str, FunnelCounts], Awaitable[None]]


@dataclass
class RunOptions:
    rerank_limit: int = RERANK_LIMIT
    retrieve_limit: int = RETRIEVE_LIMIT
    judge_concurrency: int = JUDGE_CONCURRENCY
    run_id: uuid.UUID | None = None  # a match_runs row made earlier (the API makes one)
    progress: Progress | None = None
    force: bool = False  # run even when the inputs are unchanged


@dataclass
class _Candidate:
    profile_id: uuid.UUID
    profile: ProfileData | CompanyProfileView
    preferences: list[PreferenceRecord]
    job: JobRecord
    score: float
    parts: dict[str, float] = field(default_factory=dict)
    profile_hash: str = ""


# ------------------------------------------------------------------ hashes


_PROFILE_FIELDS = {
    "headline",
    "summary",
    "years_experience",
    "seniority",
    "current_title",
    "current_company",
    "location",
    "country",
    "work_authorization",
    "experiences",
    "education",
    "skills",
}


def profile_hash(profile: ProfileData | CompanyProfileView) -> str:
    """The same for a ProfileRecord and its CompanyProfileView: only the shared fields."""
    return content_hash(profile.model_dump_json(include=_PROFILE_FIELDS))


def preferences_hash(preferences: Sequence[PreferenceData]) -> str:
    dumps = sorted(
        PreferenceData.model_validate(p, from_attributes=True).model_dump_json()
        for p in preferences
    )
    return content_hash(*dumps)


def judged_profile_hash(
    profile: ProfileData | CompanyProfileView, preferences: Sequence[PreferenceData]
) -> str:
    """The judge cache key's person half: profile, rules and prompt version."""
    return content_hash(profile_hash(profile), preferences_hash(preferences), PROMPT_VERSION)


# ------------------------------------------------------------------ query


def build_query(profile: ProfileData, preferences: Sequence[PreferenceData]) -> str:
    """Profile headline, title and top skills, plus the soft preferences that are words."""
    parts: list[str] = []
    for value in (profile.headline, profile.current_title):
        if value and value not in parts:
            parts.append(value)
    if profile.experiences:
        parts.append(profile.experiences[0].title)
    parts.extend(s.name for s in profile.skills[:QUERY_SKILLS])
    for pref in preferences:
        if pref.kind is not PreferenceKind.PREFERENCE:
            continue
        if pref.dimension is PreferenceDimension.OTHER and isinstance(pref.value, str):
            parts.append(pref.value)
        elif (
            pref.dimension in (PreferenceDimension.ROLE_TYPE, PreferenceDimension.INDUSTRY)
            and pref.operator is PreferenceOperator.IN
            and isinstance(pref.value, list)
        ):
            parts.extend(v.replace("_", " ") for v in pref.value)
    return " ".join(dict.fromkeys(p.strip() for p in parts if p.strip()))


def job_query(job: JobRecord) -> str:
    parts = [job.title, *job.skills[:QUERY_SKILLS], job.summary or job.description[:400]]
    return " ".join(p for p in parts if p)


def reach_filters(filters: JobSearchFilters, place: reach.Place) -> JobSearchFilters:
    """B25 at retrieval: only jobs in a country the person can work from, or that name none.

    Jobs that name no country pass (the include-unknown rule), and so do remote
    jobs that list the person's country. The city level is checked per job
    after retrieval (:func:`app.matching.reach.check`).
    """
    if place.relocates or place.country is None:
        return filters
    allowed = {place.country, *place.countries_any_city}
    countries = [c for c in filters.countries if c in allowed] if filters.countries else []
    return filters.model_copy(update={"countries": sorted(countries or allowed)})


# ------------------------------------------------------------------ helpers


async def _report(options: RunOptions, stage: str, counts: FunnelCounts) -> None:
    if options.progress is not None:
        try:
            await options.progress(stage, counts)
        except Exception:
            logger.exception("progress callback failed", extra={"stage": stage})


async def _open_run(
    session: AsyncSession,
    kind: MatchSubjectKind,
    subject_id: uuid.UUID,
    trigger: MatchTrigger,
    options: RunOptions,
) -> MatchRun:
    if options.run_id is not None:
        run = await session.get(MatchRun, options.run_id)
        if run is not None:
            # Not modified here: until the run ends, only the progress writer
            # (its own transaction) touches this row, so neither waits on the other.
            return run
    return await store.create_run(session, kind, subject_id, trigger)


async def _skip(
    session: AsyncSession,
    run: MatchRun,
    last: MatchRun,
    input_hash: str,
    started: float,
) -> None:
    run.skipped = True
    run.input_hash = input_hash
    run.counts = {**store.read_counts(last).model_dump(), "judged": 0, "judge_cache_hits": 0}
    run.cost_usd = 0  # type: ignore[assignment]
    run.duration_ms = int((time.monotonic() - started) * 1000)
    run.finished_at = datetime.now(UTC)
    await session.flush()


def _result(run: MatchRun, matches: list[MatchRecord]) -> MatchRunResult:
    return MatchRunResult(
        run_id=run.id,
        subject_kind=MatchSubjectKind(run.subject_kind),
        subject_id=run.subject_id,
        trigger=MatchTrigger(run.trigger),
        skipped=run.skipped,
        counts=store.read_counts(run),
        cost_usd=float(run.cost_usd or 0),
        duration_ms=run.duration_ms or 0,
        matches=matches,
    )


def _match_data(
    cand: _Candidate, verdict: JudgeVerdict, broken: PreferenceData | None
) -> MatchData:
    ruled_out_by = None
    if verdict.status is MatchStatus.RULED_OUT and isinstance(broken, PreferenceRecord):
        ruled_out_by = broken.id
    return MatchData(
        **verdict.model_dump(),
        profile_id=cand.profile_id,
        job_id=cand.job.id,
        score=cand.score,
        ruled_out_by=ruled_out_by,
    )


def _verdict_of(row: Match) -> JudgeVerdict:
    rec = store.to_record(row)
    return JudgeVerdict.model_validate(rec.model_dump(include=set(JudgeVerdict.model_fields)))


async def _judge_all(
    session: AsyncSession,
    candidates: list[_Candidate],
    run: MatchRun,
    counts: FunnelCounts,
    options: RunOptions,
) -> list[Match]:
    """Stage 4 and 5: judge (or reuse) each candidate and store it."""
    existing = await store.existing_matches(
        session, list({c.profile_id for c in candidates}), [c.job.id for c in candidates]
    )
    to_judge: list[_Candidate] = []
    stored: list[Match] = []
    for cand in candidates:
        row = existing.get((cand.profile_id, cand.job.id))
        if (
            row is not None
            and row.judged_profile_hash == cand.profile_hash
            and row.judged_job_hash == cand.job.content_hash
        ):
            counts.judge_cache_hits += 1
            # Re-apply the guard: the cached decision is still checked in code.
            verdict = _verdict_of(row)
            if store.is_held_back(row):
                # Held back for the company cap, not judged out: restore the
                # kept verdict; _hold_back applies the cap again after judging.
                before = await store.last_kept_version(session, row.id)
                if before is not None:
                    verdict = JudgeVerdict.model_validate(
                        before.model_dump(include=set(JudgeVerdict.model_fields))
                    )
            hit = rules.breaks_any(cand.preferences, cand.job)
            if verdict.status is MatchStatus.KEPT and hit is not None:
                _, pref = hit
                verdict = JudgeVerdict(
                    status=MatchStatus.RULED_OUT,
                    headline_reason=f"Ruled out: {rules.ruled_out_reason(pref, cand.job)}",
                    reasons=verdict.reasons,
                    gaps=verdict.gaps,
                    to_check=verdict.to_check,
                    ruled_out_reason=rules.ruled_out_reason(pref, cand.job),
                )
                data = _match_data(cand, verdict, pref)
            else:
                data = MatchData(
                    **verdict.model_dump(),
                    profile_id=cand.profile_id,
                    job_id=cand.job.id,
                    score=cand.score,
                    ruled_out_by=row.ruled_out_by,
                )
            stored.append(
                await store.upsert_match(
                    session,
                    data,
                    run_id=run.id,
                    judged_profile_hash=cand.profile_hash,
                    judged_job_hash=cand.job.content_hash,
                    existing=row,
                )
            )
        else:
            to_judge.append(cand)

    semaphore = asyncio.Semaphore(max(1, options.judge_concurrency))

    async def judge_one(cand: _Candidate) -> tuple[_Candidate, MatchData | None]:
        async with semaphore:
            try:
                result = await judge_pair_detailed(cand.profile, cand.preferences, cand.job)
            except Exception:
                logger.exception(
                    "judge call failed; pair left for the next run",
                    extra={"profile_id": str(cand.profile_id), "job_id": str(cand.job.id)},
                )
                return cand, None
            finally:
                done[0] += 1
                # Live progress for the person waiting: pairs judged so far.
                await _report(options, "judging", counts.model_copy(update={"judged": done[0]}))
        return cand, _match_data(cand, result.verdict, result.broken)

    done = [0]
    if to_judge:
        await _report(options, "judging", counts)
    results = await asyncio.gather(*(judge_one(c) for c in to_judge))
    for cand, judged in results:
        if judged is None:
            continue
        data = judged
        counts.judged += 1
        stored.append(
            await store.upsert_match(
                session,
                data,
                run_id=run.id,
                judged_profile_hash=cand.profile_hash,
                judged_job_hash=cand.job.content_hash,
                existing=existing.get((cand.profile_id, cand.job.id)),
            )
        )
    return stored


async def _finish(
    session: AsyncSession,
    run: MatchRun,
    counts: FunnelCounts,
    input_hash: str,
    started: float,
    meter: llm.CostMeter,
    extra: dict[str, int] | None = None,
) -> None:
    run.input_hash = input_hash
    store.write_counts(run, counts, "done", extra)
    # The gateway counted every call made inside this run's cost scope.
    run.cost_usd = meter.cost_usd
    run.duration_ms = int((time.monotonic() - started) * 1000)
    run.finished_at = datetime.now(UTC)
    await session.flush()


# ------------------------------------------------------- the list a person sees


_TITLE_TAIL = re.compile(r"\s*(\(.*?\)|\[.*?\])\s*|\s+[-–|,/]\s+.*$")


def posting_key(job: JobRecord) -> tuple[str, str]:
    """Same company and the same title once places and brackets are cut: one posting.

    "Senior Backend Engineer (Bengaluru)" and "Senior Backend Engineer - Remote"
    at one company are the same job posted twice; "Senior Engineer II" is not
    "Senior Engineer I".
    """
    title = _TITLE_TAIL.sub(" ", job.title)
    title = " ".join(re.sub(r"[^a-z0-9+#]+", " ", rules.fold(title)).split())
    company = str(job.company_id) if job.company_id else rules.fold(job.company.name)
    return company, title


def _company(job: JobRecord) -> str:
    return str(job.company_id) if job.company_id else rules.fold(job.company.name)


def diversify(ranked: Sequence[_Candidate], limit: int) -> tuple[list[_Candidate], int, int]:
    """The best ``limit`` candidates, one per posting, at most RERANK_PER_COMPANY per company.

    Returns (chosen, near-duplicates collapsed, skipped for the company cap).
    """
    seen: set[tuple[str, str]] = set()
    per_company: dict[str, int] = {}
    chosen: list[_Candidate] = []
    collapsed = capped = 0
    for cand in ranked:
        if len(chosen) >= limit:
            break
        key = posting_key(cand.job)
        if key in seen:
            collapsed += 1
            continue
        seen.add(key)
        company = _company(cand.job)
        if per_company.get(company, 0) >= RERANK_PER_COMPANY:
            capped += 1
            continue
        per_company[company] = per_company.get(company, 0) + 1
        chosen.append(cand)
    return chosen, collapsed, capped


_LABEL_RANK = {"strong_fit": 0, "fit": 1, "stretch": 2}


async def _hold_back(
    session: AsyncSession, src: MatchSources, profile_id: uuid.UUID, run: MatchRun
) -> int:
    """Keep at most KEPT_PER_COMPANY kept matches per company, best first; hold back the rest.

    A held-back match is stored as ``ruled_out`` with a reason that starts
    "held back" (the contract has no separate status yet), keeping the judge's
    reasons so it can be restored.
    """
    kept = await store.kept_for_profile(session, profile_id)
    if len(kept) <= KEPT_PER_COMPANY:
        return 0
    jobs = {j.id: j for j in await src.get_jobs(session, [r.job_id for r in kept])}
    kept.sort(key=lambda r: (_LABEL_RANK.get(r.label or "", 3), -(r.score or 0), str(r.id)))
    per_company: dict[str, int] = {}
    held = 0
    for row in kept:
        job = jobs.get(row.job_id)
        if job is None:
            continue
        company = _company(job)
        per_company[company] = per_company.get(company, 0) + 1
        if per_company[company] <= KEPT_PER_COMPANY:
            continue
        verdict = _verdict_of(row)
        reason = (
            f"{store.HELD_BACK_PREFIX} {KEPT_PER_COMPANY} better {job.company.name} jobs are already "
            f"in your list (was {row.label or 'kept'})"
        )
        data = MatchData(
            **{
                **verdict.model_dump(),
                "status": MatchStatus.RULED_OUT,
                "label": None,
                "appeal": None,
                "ruled_out_reason": reason,
                "headline_reason": f"Held back: {verdict.headline_reason}",
            },
            profile_id=profile_id,
            job_id=job.id,
            score=row.score,
        )
        # The judge hashes stay: the next run restores the kept verdict from
        # match_history without a judge call, and the cap decides again.
        await store.upsert_match(
            session,
            data,
            run_id=run.id,
            judged_profile_hash=row.judged_profile_hash,
            judged_job_hash=row.judged_job_hash,
            existing=row,
        )
        held += 1
    return held


# ------------------------------------------------------- person -> jobs


async def run_profile(
    session: AsyncSession,
    profile_id: uuid.UUID,
    trigger: MatchTrigger,
    options: RunOptions | None = None,
) -> MatchRunResult:
    with llm.cost_scope() as meter:
        return await _run_profile(session, profile_id, trigger, options, meter)


async def _run_profile(
    session: AsyncSession,
    profile_id: uuid.UUID,
    trigger: MatchTrigger,
    options: RunOptions | None,
    meter: llm.CostMeter,
) -> MatchRunResult:
    options = options or RunOptions()
    src: MatchSources = get_sources()
    started = time.monotonic()

    profile = await src.get_profile(session, profile_id)  # NotFoundError propagates
    preferences = await src.list_active_preferences(session, profile_id)
    blocked = [d.lower() for d in await src.list_blocked_domains(session, profile_id)]
    dealbreakers = [p for p in preferences if p.kind is PreferenceKind.DEALBREAKER]
    compiled = rules.compile_dealbreakers(preferences, blocked_domains=blocked)
    for pref, why in compiled.rejected:
        logger.warning("dealbreaker not compiled", extra={"rule": pref.statement, "why": why})

    run = await _open_run(session, MatchSubjectKind.PROFILE, profile_id, trigger, options)
    counts = FunnelCounts()
    extra: dict[str, int] = {}  # counts the contract has no field for yet, kept on the run

    # Stage 1: hard filter.
    open_jobs = await src.count_jobs(session, JobSearchFilters(exclude_company_domains=blocked))
    counts.eligible = await src.count_jobs(session, compiled.filters)
    counts.removed_by_dealbreaker = max(0, open_jobs - counts.eligible)
    await _report(options, "filtered", counts)

    # Stage 2: retrieval, only where the person can work from (B25).
    place = reach.place_of(profile, preferences)
    reachable = reach_filters(compiled.filters, place)
    if reachable is not compiled.filters:
        extra["removed_by_location"] = max(
            0, counts.eligible - await src.count_jobs(session, reachable)
        )
    query = build_query(profile, preferences)
    hits = await src.search_jobs(
        session,
        query=query,
        filters=reachable,
        limit=max(options.retrieve_limit, min(RETRIEVE_FETCH, 2 * options.retrieve_limit)),
    )
    blocked_set = set(blocked)
    clean = []
    leaked: list[tuple[JobRecord, PreferenceData]] = []
    unreachable: list[tuple[JobRecord, str]] = []
    for hit in hits:
        if (hit.job.company.domain or "").lower() in blocked_set or hit.job.closed_at is not None:
            continue
        broken = rules.breaks_any(dealbreakers, hit.job)
        if broken is not None:
            leaked.append((hit.job, broken[1]))  # the filter let it through; the guard does not
            continue
        where = reach.check(place, hit.job)
        if where.blocks:
            unreachable.append((hit.job, where.reason or "not where you live"))
            continue
        clean.append(hit)
    clean = clean[: options.retrieve_limit]
    counts.retrieved = len(clean)
    await _report(options, "retrieved", counts)

    hash_ = content_hash(
        ENGINE_VERSION,
        PROMPT_VERSION,
        profile_hash(profile),
        preferences_hash(preferences),
        json.dumps(sorted(blocked)),
        *sorted(f"{h.job.id}:{h.job.content_hash}" for h in clean),
    )
    last = await store.last_completed_run(session, MatchSubjectKind.PROFILE, profile_id)
    if not options.force and last is not None and last.input_hash == hash_ and last.id != run.id:
        await _skip(session, run, last, hash_, started)
        await _report(options, "skipped", store.read_counts(run))
        return _result(
            run, await store.list_for_profile(session, profile_id, status=None, limit=50, offset=0)
        )

    # Stage 1b: what each dealbreaker removed (a sample, in the person's terms).
    ruled: dict[uuid.UUID, tuple[JobRecord, PreferenceData]] = {
        job.id: (job, pref) for job, pref in leaked
    }
    for pref in compiled.compiled:
        others = [p for p in dealbreakers if p is not pref]
        without = rules.compile_dealbreakers(others, blocked_domains=blocked).filters
        sample = await src.search_jobs(
            session, query=query, filters=without, limit=RULED_OUT_SEARCH_LIMIT
        )
        taken = 0
        for hit in sample:
            if taken >= RULED_OUT_SAMPLE_PER_RULE:
                break
            if hit.job.id in ruled or rules.evaluate(pref, hit.job) is not rules.Outcome.BREAKS:
                continue
            ruled[hit.job.id] = (hit.job, pref)
            taken += 1
    p_hash = judged_profile_hash(profile, preferences)
    existing_ruled = await store.existing_matches(session, [profile_id], list(ruled))
    for job, pref in ruled.values():
        reason = rules.ruled_out_reason(pref, job)
        data = MatchData(
            profile_id=profile_id,
            job_id=job.id,
            status=MatchStatus.RULED_OUT,
            headline_reason=f"Ruled out: {reason}",
            ruled_out_reason=reason,
            ruled_out_by=pref.id if isinstance(pref, PreferenceRecord) else None,
        )
        await store.upsert_match(
            session,
            data,
            run_id=run.id,
            judged_profile_hash=None,
            judged_job_hash=None,
            existing=existing_ruled.get((profile_id, job.id)),
        )
        counts.ruled_out += 1
    # A few of what the city check removed, so the person can see why (B25).
    existing_far = await store.existing_matches(
        session, [profile_id], [j.id for j, _ in unreachable[:RULED_OUT_SAMPLE_PER_RULE]]
    )
    for job, reason in unreachable[:RULED_OUT_SAMPLE_PER_RULE]:
        if job.id in ruled:
            continue
        await store.upsert_match(
            session,
            MatchData(
                profile_id=profile_id,
                job_id=job.id,
                status=MatchStatus.RULED_OUT,
                headline_reason=f"Ruled out: {reason}",
                ruled_out_reason=reason,
            ),
            run_id=run.id,
            judged_profile_hash=None,
            judged_job_hash=None,
            existing=existing_far.get((profile_id, job.id)),
        )
        counts.ruled_out += 1
    extra["unreachable_in_retrieval"] = len(unreachable)

    # Stage 3: rerank.
    scored = []
    for rank, hit in enumerate(clean):
        similarity = (
            hit.vector_score
            if hit.vector_score is not None
            else similarity_from_rank(rank, len(clean))
        )
        result = score_job(
            similarity=similarity, profile=profile, preferences=preferences, job=hit.job
        )
        scored.append(
            _Candidate(
                profile_id=profile_id,
                profile=profile,
                preferences=preferences,
                job=hit.job,
                score=result.score,
                parts=result.parts,
                profile_hash=p_hash,
            )
        )
    scored.sort(key=lambda c: (-c.score, str(c.job.id)))
    top, collapsed, capped = diversify(scored, options.rerank_limit)
    extra["collapsed_duplicates"] = collapsed
    extra["capped_per_company"] = capped
    counts.reranked = len(top)
    await _report(options, "reranked", counts)

    # Stage 4 and 5: judge and store.
    stored = await _judge_all(session, top, run, counts, options)

    # Older kept matches must still keep today's dealbreakers and blocks.
    await _recheck_kept(session, src, profile_id, dealbreakers, blocked_set, run, place)
    # The list the person sees: at most KEPT_PER_COMPANY of one company.
    extra["held_back"] = await _hold_back(session, src, profile_id, run)
    counts.kept = sum(1 for r in stored if r.status == MatchStatus.KEPT.value)
    counts.ruled_out += sum(1 for r in stored if r.status == MatchStatus.RULED_OUT.value)

    await _finish(session, run, counts, hash_, started, meter, extra)
    await _report(options, "done", counts)
    matches = [store.to_record(r) for r in stored]
    return _result(run, matches)


async def _recheck_kept(
    session: AsyncSession,
    src: MatchSources,
    profile_id: uuid.UUID,
    dealbreakers: Sequence[PreferenceRecord],
    blocked: set[str],
    run: MatchRun,
    place: reach.Place,
) -> None:
    kept = [r for r in await store.kept_for_profile(session, profile_id) if r.run_id != run.id]
    if not kept:
        return
    jobs = {j.id: j for j in await src.get_jobs(session, [r.job_id for r in kept])}
    for row in kept:
        job = jobs.get(row.job_id)
        if job is None:
            continue
        hit = rules.breaks_any(dealbreakers, job)
        reason: str | None = None
        by: uuid.UUID | None = None
        where = reach.check(place, job)
        if hit is not None:
            reason, by = rules.ruled_out_reason(hit[1], job), dealbreakers[hit[0]].id
        elif where.blocks:
            reason = where.reason  # B25: judged before the location rule existed
        elif (job.company.domain or "").lower() in blocked:
            reason = "you hid your profile from this employer"
        elif job.closed_at is not None:
            reason = "the job has closed"
        if reason is None:
            continue
        verdict = _verdict_of(row)
        data = MatchData(
            **{
                **verdict.model_dump(),
                "status": MatchStatus.RULED_OUT,
                "label": None,
                "appeal": None,
                "ruled_out_reason": reason,
                "headline_reason": f"Ruled out: {reason}",
            },
            profile_id=profile_id,
            job_id=job.id,
            score=row.score,
            ruled_out_by=by,
        )
        await store.upsert_match(
            session,
            data,
            run_id=run.id,
            judged_profile_hash=row.judged_profile_hash,
            judged_job_hash=row.judged_job_hash,
            existing=row,
        )


# ------------------------------------------------------- job -> people


async def run_job(
    session: AsyncSession,
    job_id: uuid.UUID,
    trigger: MatchTrigger,
    options: RunOptions | None = None,
) -> MatchRunResult:
    with llm.cost_scope() as meter:
        return await _run_job(session, job_id, trigger, options, meter)


async def _run_job(
    session: AsyncSession,
    job_id: uuid.UUID,
    trigger: MatchTrigger,
    options: RunOptions | None,
    meter: llm.CostMeter,
) -> MatchRunResult:
    options = options or RunOptions()
    src = get_sources()
    started = time.monotonic()

    job = await src.get_job(session, job_id)  # NotFoundError propagates
    run = await _open_run(session, MatchSubjectKind.JOB, job_id, trigger, options)
    counts = FunnelCounts()

    # Stage 2 first here: the people search applies visibility and blocks itself,
    # for the organization that claimed this company. A company no organization
    # has claimed has nobody to show people to, so it retrieves no one.
    organization_id = await src.organization_for_company(session, job.company_id)
    hits = (
        await src.search_profiles(
            session,
            organization_id=organization_id,
            query=job_query(job),
            filters=ProfileSearchFilters(),
            limit=options.retrieve_limit,
        )
        if organization_id is not None
        else []
    )
    domain = (job.company.domain or "").lower()
    candidates: list[tuple[int, CompanyProfileView, list[PreferenceRecord], float | None]] = []
    ruled: list[tuple[CompanyProfileView, PreferenceRecord]] = []
    for rank, hit in enumerate(hits):
        pid = hit.profile.id
        if domain and domain in {d.lower() for d in await src.list_blocked_domains(session, pid)}:
            continue  # belt and braces: the search should already hide them
        prefs = await src.list_active_preferences(session, pid)
        broken = rules.breaks_any(prefs, job)
        if broken is not None:
            ruled.append((hit.profile, prefs[broken[0]]))
            continue
        candidates.append((rank, hit.profile, prefs, hit.vector_score))
    counts.retrieved = len(hits)
    counts.removed_by_dealbreaker = len(ruled)
    counts.eligible = len(candidates)
    await _report(options, "retrieved", counts)

    hash_ = content_hash(
        ENGINE_VERSION,
        PROMPT_VERSION,
        job.content_hash,
        *sorted(
            f"{p.id}:{profile_hash(p)}:{preferences_hash(prefs)}" for _, p, prefs, _ in candidates
        ),
        *sorted(f"x{p.id}:{pref.id}" for p, pref in ruled),
    )
    last = await store.last_completed_run(session, MatchSubjectKind.JOB, job_id)
    if not options.force and last is not None and last.input_hash == hash_ and last.id != run.id:
        await _skip(session, run, last, hash_, started)
        return _result(run, await store.list_for_job(session, job_id))

    existing_ruled = await store.existing_matches(session, [p.id for p, _ in ruled], [job.id])
    for view, pref in ruled:
        reason = rules.ruled_out_reason(pref, job)
        await store.upsert_match(
            session,
            MatchData(
                profile_id=view.id,
                job_id=job.id,
                status=MatchStatus.RULED_OUT,
                headline_reason=f"Ruled out: {reason}",
                ruled_out_reason=reason,
                ruled_out_by=pref.id,
            ),
            run_id=run.id,
            judged_profile_hash=None,
            judged_job_hash=None,
            existing=existing_ruled.get((view.id, job.id)),
        )
        counts.ruled_out += 1

    scored = []
    for rank, view, prefs, vector_score in candidates:
        similarity = (
            vector_score if vector_score is not None else similarity_from_rank(rank, len(hits))
        )
        result = score_job(similarity=similarity, profile=view, preferences=prefs, job=job)
        scored.append(
            _Candidate(
                profile_id=view.id,
                profile=view,
                preferences=prefs,
                job=job,
                score=result.score,
                parts=result.parts,
                profile_hash=judged_profile_hash(view, prefs),
            )
        )
    scored.sort(key=lambda c: (-c.score, str(c.profile_id)))
    top = scored[: options.rerank_limit]
    counts.reranked = len(top)
    await _report(options, "reranked", counts)

    stored = await _judge_all(session, top, run, counts, options)
    counts.kept = sum(1 for r in stored if r.status == MatchStatus.KEPT.value)
    counts.ruled_out += sum(1 for r in stored if r.status == MatchStatus.RULED_OUT.value)

    await _finish(session, run, counts, hash_, started, meter)
    await _report(options, "done", counts)
    return _result(run, await store.list_for_job(session, job_id, run_id=run.id))
