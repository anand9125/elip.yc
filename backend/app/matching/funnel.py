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
from app.matching import store
from app.matching.judge import PROMPT_VERSION, judge_pair_detailed
from app.matching.models import Match, MatchRun
from app.matching.rerank import score_job, similarity_from_rank
from app.matching.sources import MatchSources, get_sources

logger = logging.getLogger(__name__)

ENGINE_VERSION = "match-engine.v1"
RETRIEVE_LIMIT = 200
RERANK_LIMIT = 30
RULED_OUT_SAMPLE_PER_RULE = 3
RULED_OUT_SEARCH_LIMIT = 100
JUDGE_CONCURRENCY = 6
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
) -> None:
    run.input_hash = input_hash
    store.write_counts(run, counts, "done")
    # The gateway counted every call made inside this run's cost scope.
    run.cost_usd = meter.cost_usd
    run.duration_ms = int((time.monotonic() - started) * 1000)
    run.finished_at = datetime.now(UTC)
    await session.flush()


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

    # Stage 1: hard filter.
    open_jobs = await src.count_jobs(session, JobSearchFilters(exclude_company_domains=blocked))
    counts.eligible = await src.count_jobs(session, compiled.filters)
    counts.removed_by_dealbreaker = max(0, open_jobs - counts.eligible)
    await _report(options, "filtered", counts)

    # Stage 2: retrieval.
    query = build_query(profile, preferences)
    hits = await src.search_jobs(
        session, query=query, filters=compiled.filters, limit=options.retrieve_limit
    )
    blocked_set = set(blocked)
    clean = []
    leaked: list[tuple[JobRecord, PreferenceData]] = []
    for hit in hits:
        if (hit.job.company.domain or "").lower() in blocked_set or hit.job.closed_at is not None:
            continue
        broken = rules.breaks_any(dealbreakers, hit.job)
        if broken is not None:
            leaked.append((hit.job, broken[1]))  # the filter let it through; the guard does not
            continue
        clean.append(hit)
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
    top = scored[: options.rerank_limit]
    counts.reranked = len(top)
    await _report(options, "reranked", counts)

    # Stage 4 and 5: judge and store.
    stored = await _judge_all(session, top, run, counts, options)
    counts.kept = sum(1 for r in stored if r.status == MatchStatus.KEPT.value)
    counts.ruled_out += sum(1 for r in stored if r.status == MatchStatus.RULED_OUT.value)

    # Older kept matches must still keep today's dealbreakers and blocks.
    await _recheck_kept(session, src, profile_id, dealbreakers, blocked_set, run)

    await _finish(session, run, counts, hash_, started, meter)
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
        if hit is not None:
            reason, by = rules.ruled_out_reason(hit[1], job), dealbreakers[hit[0]].id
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
