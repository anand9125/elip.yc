"""The funnel end to end on the seeded fixtures, with a fake judge that keeps everything.

A judge that keeps every job is the worst case for dealbreakers: whatever
the hard filter lets through, only the in-code guard stands between it and a
kept match. ``test_no_kept_match_breaks_a_dealbreaker_for_any_fixture_person``
is the test that fails if one ever gets through.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import MatchStatus, MatchTrigger, PreferenceKind
from app.core.errors import NotFoundError
from app.matching import dealbreakers as rules
from app.matching import funnel, grounding, reach, service
from app.matching.models import Match, MatchHistory, MatchRun
from tests.matching.conftest import judge_calls, profile_id_for
from tests.matching.fixture_sources import FixtureSources

INDEX = json.loads(
    (Path(__file__).resolve().parents[2] / "fixtures" / "resumes" / "index.json").read_text()
)
EMAILS = [entry["email"] for entry in INDEX]

pytestmark = pytest.mark.usefixtures("sources", "judge_keeps_all")


async def assert_no_kept_match_breaks_a_dealbreaker(
    session: AsyncSession, sources: FixtureSources, profile_id: uuid.UUID
) -> int:
    """The acceptance check: every kept match against every active dealbreaker."""
    prefs = await sources.list_active_preferences(session, profile_id)
    dealbreakers = [p for p in prefs if p.kind is PreferenceKind.DEALBREAKER]
    kept = await service.list_matches(session, profile_id, status=MatchStatus.KEPT, limit=200)
    jobs = {j.id: j for j in await sources.get_jobs(session, [m.job_id for m in kept])}
    for match in kept:
        for pref in dealbreakers:
            outcome = rules.evaluate(pref, jobs[match.job_id])
            assert outcome is not rules.Outcome.BREAKS, (jobs[match.job_id].title, pref.statement)
    profile = await sources.get_profile(session, profile_id)
    for match in kept:  # and B25: nothing the person cannot work from
        assert not reach.check_pair(profile, prefs, jobs[match.job_id]).blocks
    companies = Counter(jobs[m.job_id].company.name for m in kept)
    assert max(companies.values(), default=0) <= funnel.KEPT_PER_COMPANY
    return len(kept)


async def test_no_kept_match_breaks_a_dealbreaker_for_any_fixture_person(
    seeded: AsyncSession, sources: FixtureSources
) -> None:
    total_kept = 0
    for email in EMAILS:
        pid = await profile_id_for(seeded, email)
        result = await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
        # B25: some people can take few or none of the 300 fixture jobs.
        assert result.counts.judged == result.counts.reranked
        total_kept += await assert_no_kept_match_breaks_a_dealbreaker(seeded, sources, pid)
    assert total_kept > 0


async def test_a_run_stores_kept_and_ruled_out_with_all_fields(
    seeded: AsyncSession, sources: FixtureSources
) -> None:
    pid = await profile_id_for(seeded, "asha.rao@example.com")
    result = await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
    c = result.counts
    assert c.eligible + c.removed_by_dealbreaker == 300
    assert c.removed_by_dealbreaker >= 70  # Asha: no fintech, and 70 fixture jobs are fintech
    assert c.retrieved <= 200 and c.reranked == min(30, c.retrieved) and c.judged == c.reranked
    assert c.judged > 0
    assert c.kept > 0 and c.ruled_out > 0
    assert result.duration_ms > 0

    run = await seeded.get(MatchRun, result.run_id)
    assert run is not None and run.finished_at is not None and run.input_hash

    kept = await service.list_matches(seeded, pid, status=MatchStatus.KEPT)
    assert kept and all(m.label and m.reasons and m.headline_reason for m in kept)
    assert [m.score for m in kept] == sorted((m.score or 0 for m in kept), reverse=True)

    ruled = await service.list_matches(seeded, pid, status=MatchStatus.RULED_OUT)
    sampled = [m for m in ruled if m.ruled_out_by is not None]
    assert 1 <= len(sampled) <= 3  # one compiled dealbreaker, up to three examples
    prefs = await sources.list_active_preferences(seeded, pid)
    fintech_rule = next(p for p in prefs if p.kind is PreferenceKind.DEALBREAKER)
    for m in sampled:
        assert m.ruled_out_by == fintech_rule.id
        assert m.ruled_out_reason and m.ruled_out_reason.split(";")[0] in {"fintech", "crypto"}


async def test_every_stored_reason_and_gap_passes_the_grounding_check(
    seeded: AsyncSession, sources: FixtureSources
) -> None:
    for email in EMAILS[:4]:
        pid = await profile_id_for(seeded, email)
        await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
        profile = await sources.get_profile(seeded, pid)
        prefs = await sources.list_active_preferences(seeded, pid)
        matches = await service.list_matches(seeded, pid, limit=200)
        jobs = {j.id: j for j in await sources.get_jobs(seeded, [m.job_id for m in matches])}
        for m in matches:
            problems = grounding.check_stored(m.reasons, m.gaps, profile, prefs, jobs[m.job_id])
            assert problems == [], problems
        # The fake judge always invents one reason and one gap; both were dropped.
        assert all("Nobel" not in r for m in matches for r in m.reasons)


async def test_a_second_run_with_nothing_changed_makes_no_judge_calls(
    seeded: AsyncSession,
) -> None:
    pid = await profile_id_for(seeded, "wei.tan@example.com")
    first = await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
    calls = judge_calls()
    assert calls == first.counts.judged > 0

    second = await service.run_for_profile(seeded, pid, MatchTrigger.DAILY)
    assert second.skipped
    assert judge_calls() == calls
    assert second.counts.judged == 0
    assert second.matches

    # Even a forced run reuses every judged pair from the cache.
    from app.matching import funnel

    forced = await funnel.run_profile(
        seeded, pid, MatchTrigger.ON_DEMAND, funnel.RunOptions(force=True)
    )
    assert not forced.skipped
    assert judge_calls() == calls
    assert forced.counts.judged == 0 and forced.counts.judge_cache_hits == first.counts.judged
    runs = await seeded.scalar(select(func.count()).select_from(MatchRun))
    assert runs == 3


async def test_a_new_dealbreaker_reruns_and_retires_old_kept_matches(
    seeded: AsyncSession, sources: FixtureSources
) -> None:
    from app.people.models import Preference

    pid = await profile_id_for(seeded, "lena.vogel@example.com")
    await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
    kept_before = await service.list_matches(seeded, pid, status=MatchStatus.KEPT, limit=200)
    jobs = await sources.get_jobs(seeded, [m.job_id for m in kept_before])
    industries = sorted({rules.job_industry(j) for j in jobs if rules.job_industry(j)})
    assert industries
    seeded.add(
        Preference(
            profile_id=pid,
            kind="dealbreaker",
            dimension="industry",
            operator="not_in",
            value=[industries[0]],
            weight=1.0,
            statement=f"Nothing in {industries[0]}",
        )
    )
    await seeded.flush()

    calls = judge_calls()
    result = await service.run_for_profile(seeded, pid, MatchTrigger.PREFERENCE_CHANGE)
    assert not result.skipped
    assert judge_calls() > calls  # new rules: a new cache key
    await assert_no_kept_match_breaks_a_dealbreaker(seeded, sources, pid)
    history = await seeded.scalar(select(func.count()).select_from(MatchHistory))
    assert history and history > 0  # changed rows kept their old version


async def test_a_blocked_employer_never_appears(seeded: AsyncSession) -> None:
    from app.people.models import EmployerBlock

    pid = await profile_id_for(seeded, "asha.rao@example.com")
    first = await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
    assert first.matches
    blocked_job = next(m for m in first.matches if m.status is MatchStatus.KEPT)
    domain = (await FixtureSources().get_job(seeded, blocked_job.job_id)).company.domain
    assert domain
    seeded.add(EmployerBlock(profile_id=pid, company_domain=domain))
    await seeded.flush()
    await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
    kept = await service.list_matches(seeded, pid, status=MatchStatus.KEPT, limit=200)
    jobs = await FixtureSources().get_jobs(seeded, [m.job_id for m in kept])
    assert all(j.company.domain != domain for j in jobs)


async def test_run_for_job_returns_a_ranked_shortlist(seeded: AsyncSession) -> None:
    from app.jobs.models import Job

    job_ids = (
        await seeded.scalars(
            select(Job.id).where(Job.role_type == "engineering").order_by(Job.id).limit(3)
        )
    ).all()
    for job_id in job_ids:
        result = await service.run_for_job(seeded, job_id, MatchTrigger.ON_DEMAND)
        assert result.counts.retrieved == 12
        assert result.counts.judged + result.counts.judge_cache_hits == result.counts.reranked
        kept = [m for m in result.matches if m.status is MatchStatus.KEPT]
        assert all(m.appeal for m in kept)
        assert [m.score for m in kept] == sorted((m.score or 0 for m in kept), reverse=True)
        again = await service.run_for_job(seeded, job_id, MatchTrigger.ON_DEMAND)
        assert again.skipped


async def test_unknown_subjects_raise_not_found(seeded: AsyncSession) -> None:
    with pytest.raises(NotFoundError):
        await service.run_for_profile(seeded, uuid.uuid4(), MatchTrigger.ON_DEMAND)
    with pytest.raises(NotFoundError):
        await service.run_for_job(seeded, uuid.uuid4(), MatchTrigger.ON_DEMAND)


async def test_a_failed_judge_call_leaves_the_pair_for_next_time(seeded: AsyncSession) -> None:
    from app import llm
    from app.matching.judge import PURPOSE

    def broken(messages: object) -> dict[str, str]:
        return {"nonsense": "x"}

    llm.fake_llm.on_structured(PURPOSE, broken)
    pid = await profile_id_for(seeded, "wei.tan@example.com")
    result = await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
    assert result.counts.judged == 0 and result.counts.kept == 0
    stored = await seeded.scalar(
        select(func.count()).select_from(Match).where(Match.judged_job_hash.is_not(None))
    )
    assert stored == 0


async def test_held_back_matches_are_flagged_and_counted(
    seeded: AsyncSession, sources: FixtureSources
) -> None:
    """B.1 (P2-S8): a match held back by the per-company cap is distinguishable from
    one ruled out, and the run's funnel counts carry the new fields."""
    seen_held = 0
    for email in EMAILS:
        pid = await profile_id_for(seeded, email)
        result = await service.run_for_profile(seeded, pid, MatchTrigger.ON_DEMAND)
        ruled = await service.list_matches(seeded, pid, status=MatchStatus.RULED_OUT, limit=200)
        held = [m for m in ruled if m.held_back]
        assert result.counts.held_back == len(held)
        for m in held:
            assert m.ruled_out_reason and m.ruled_out_reason.startswith("held back:")
        assert not any(m.held_back for m in ruled if m not in held)
        kept = await service.list_matches(seeded, pid, status=MatchStatus.KEPT, limit=200)
        assert not any(m.held_back for m in kept)
        seen_held += len(held)
    assert seen_held > 0  # the keep-everything judge fills some companies past the cap
