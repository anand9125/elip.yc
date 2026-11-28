"""A fixture-backed stand-in for ``jobs.service`` and ``people.service``.

The real services are built in parallel (P1-S2, P1-S3). Until they land, the
funnel is tested and measured against this: it reads the seeded tables
directly, which is allowed here in the tests folder and nowhere else, and
implements the contract semantics of each function the funnel calls:

* ``search_jobs``: filters applied first (``passes``), then a vector leg
  (cosine against the stored vectors, query embedded with the fake embedder)
  and a full-text leg (``ts_rank`` over ``search_vector``, query words OR-ed),
  merged by reciprocal rank fusion.
* ``search_profiles``: visible profiles only, minus those that block the
  company, ranked the same way over the profile vectors.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.contracts import (
    CompanyData,
    CompanyProfileView,
    EducationData,
    ExperienceData,
    JobRecord,
    JobSearchFilters,
    JobSearchHit,
    PreferenceRecord,
    ProfileRecord,
    ProfileSearchFilters,
    ProfileSearchHit,
    SkillData,
    WorkMode,
)
from app.core.errors import NotFoundError
from app.matching.dealbreakers import fold

RRF_K = 60

_JOB_SQL = """
SELECT j.*, c.name AS c_name, c.domain AS c_domain, c.logo_url AS c_logo, c.industry AS c_industry,
       c.size AS c_size, c.is_customer AS c_is_customer, s.kind AS s_kind, s.board_token AS s_board
FROM jobs j JOIN companies c ON c.id = j.company_id LEFT JOIN job_sources s ON s.id = j.source_id
"""


def _job(row: Any) -> JobRecord:
    m = row._mapping
    return JobRecord(
        id=m["id"],
        company_id=m["company_id"],
        company=CompanyData(
            name=m["c_name"],
            domain=m["c_domain"],
            logo_url=m["c_logo"],
            industry=m["c_industry"],
            size=m["c_size"],
            is_customer=m["c_is_customer"],
        ),
        source=m["s_kind"] or "hosted",
        board_token=m["s_board"],
        external_id=m["external_id"],
        url=m["url"],
        title=m["title"],
        description=m["description"],
        locations=list(m["locations"] or []),
        country_codes=list(m["country_codes"] or []),
        work_mode=m["work_mode"],
        seniority=m["seniority"],
        employment_type=m["employment_type"],
        role_type=m["role_type"],
        salary_min=m["salary_min"],
        salary_max=m["salary_max"],
        salary_currency=m["salary_currency"],
        industry=m["industry"],
        skills=list(m["skills"] or []),
        summary=m["summary"],
        origin=m["origin"],
        posted_at=m["posted_at"],
        content_hash=m["content_hash"],
        first_seen=m["first_seen"],
        last_seen=m["last_seen"],
        closed_at=m["closed_at"],
    )


def _in(value: str | None, allowed: Sequence[str], include_unknown: bool) -> bool:
    if not allowed:
        return True
    if value is None:
        return include_unknown
    return value in [str(a) for a in allowed]


def _not_in(value: str | None, excluded: Sequence[str]) -> bool:
    return value is None or value not in [str(e) for e in excluded]


def passes(f: JobSearchFilters, job: JobRecord) -> bool:
    """The filter semantics the funnel expects from ``jobs.service`` (see the report)."""
    unknown = f.include_unknown
    if f.open_only and job.closed_at is not None:
        return False
    if f.origin is not None and job.origin != f.origin:
        return False
    industry = job.industry or job.company.industry
    checks = [
        _in(job.work_mode, f.work_modes, unknown),
        _in(job.seniority, f.seniorities, unknown),
        _in(job.employment_type, f.employment_types, unknown),
        _in(job.role_type, f.role_types, unknown),
        _in(industry, f.industries, unknown),
        _in(job.company.size, f.company_sizes, unknown),
        _not_in(job.work_mode, f.exclude_work_modes),
        _not_in(job.seniority, f.exclude_seniorities),
        _not_in(job.role_type, f.exclude_role_types),
        _not_in(industry, f.exclude_industries),
        _not_in(job.company.size, f.exclude_company_sizes),
    ]
    if not all(checks):
        return False
    if (job.company.domain or "").lower() in {d.lower() for d in f.exclude_company_domains}:
        return False
    if job.company_id in f.exclude_company_ids or job.id in f.exclude_job_ids:
        return False
    countries = set(job.country_codes)
    places = [fold(p) for p in job.locations]
    if f.countries or f.cities:
        hit = bool(countries & set(f.countries)) or any(
            fold(c) in p for c in f.cities for p in places
        )
        if not hit:
            # Unclear (nothing stated, or remote without a country we can test)
            # passes when include_unknown; a clear miss never does.
            unclear = (not countries and not places) or (
                job.work_mode is WorkMode.REMOTE and (not countries or not f.countries)
            )
            if not (unclear and unknown):
                return False
    if countries & set(f.exclude_countries):
        return False
    if any(fold(c) in p for c in f.exclude_cities for p in places):
        return False
    if f.salary_currency and (f.salary_min is not None or f.salary_max is not None):
        if job.salary_currency == f.salary_currency:
            top = job.salary_max if job.salary_max is not None else job.salary_min
            bottom = job.salary_min if job.salary_min is not None else job.salary_max
            if f.salary_min is not None and top is not None and top < f.salary_min:
                return False
            if f.salary_max is not None and bottom is not None and bottom > f.salary_max:
                return False
        elif not unknown:
            return False
    return not (f.first_seen_after is not None and job.first_seen < f.first_seen_after)


def _or_query(query: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9+#]+", query) if len(w) > 1]
    return " OR ".join(dict.fromkeys(words))


def _rrf(*legs: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    scores: dict[uuid.UUID, float] = {}
    for leg in legs:
        for rank, item in enumerate(leg):
            scores[item] = scores.get(item, 0.0) + 1.0 / (RRF_K + rank + 1)
    return scores


class FixtureSources:
    """Implements ``app.matching.sources.MatchSources`` over the seeded tables."""

    def __init__(self) -> None:
        self.search_calls = 0

    # ------------------------------------------------------------- jobs

    async def _all_jobs(self, session: AsyncSession) -> list[JobRecord]:
        return [_job(r) for r in await session.execute(text(_JOB_SQL))]

    async def search_jobs(
        self,
        session: AsyncSession,
        *,
        query: str | None = None,
        embedding: list[float] | None = None,
        filters: JobSearchFilters | None = None,
        limit: int = 50,
    ) -> list[JobSearchHit]:
        self.search_calls += 1
        f = filters or JobSearchFilters()
        jobs = {j.id: j for j in await self._all_jobs(session) if passes(f, j)}
        if not jobs:
            return []
        if query is None and embedding is None:
            ordered = sorted(jobs.values(), key=lambda j: j.first_seen, reverse=True)
            return [JobSearchHit(job=j, score=0.0) for j in ordered[:limit]]
        vector = embedding or llm.fake_embedding(query or "")
        vec_rows = await session.execute(
            text(
                "SELECT id, 1 - (embedding <=> CAST(:q AS vector)) AS sim FROM jobs "
                "WHERE embedding IS NOT NULL AND id = ANY(:ids) ORDER BY sim DESC, id"
            ),
            {"q": str(vector), "ids": list(jobs)},
        )
        vec = [(r.id, float(r.sim)) for r in vec_rows]
        txt: list[tuple[uuid.UUID, float]] = []
        if query:
            txt_rows = await session.execute(
                text(
                    "SELECT id, ts_rank(search_vector, websearch_to_tsquery('english', :q)) AS r "
                    "FROM jobs WHERE id = ANY(:ids) "
                    "AND search_vector @@ websearch_to_tsquery('english', :q) ORDER BY r DESC, id"
                ),
                {"q": _or_query(query), "ids": list(jobs)},
            )
            txt = [(r.id, float(r.r)) for r in txt_rows]
        fused = _rrf([i for i, _ in vec], [i for i, _ in txt])
        vmap, tmap = dict(vec), dict(txt)
        ordered_ids = sorted(fused, key=lambda i: (-fused[i], str(i)))[: min(limit, 500)]
        return [
            JobSearchHit(
                job=jobs[i], score=fused[i], vector_score=vmap.get(i), text_score=tmap.get(i)
            )
            for i in ordered_ids
        ]

    async def count_jobs(self, session: AsyncSession, filters: JobSearchFilters) -> int:
        return sum(1 for j in await self._all_jobs(session) if passes(filters, j))

    async def get_job(self, session: AsyncSession, job_id: uuid.UUID) -> JobRecord:
        rows = (await session.execute(text(_JOB_SQL + " WHERE j.id = :id"), {"id": job_id})).all()
        if not rows:
            raise NotFoundError("No such job.")
        return _job(rows[0])

    async def get_jobs(
        self, session: AsyncSession, job_ids: Sequence[uuid.UUID]
    ) -> list[JobRecord]:
        if not job_ids:
            return []
        rows = await session.execute(
            text(_JOB_SQL + " WHERE j.id = ANY(:ids)"), {"ids": list(job_ids)}
        )
        by_id = {j.id: j for j in (_job(r) for r in rows)}
        return [by_id[i] for i in job_ids if i in by_id]

    # ----------------------------------------------------------- people

    async def _profile_parts(self, session: AsyncSession, profile_id: uuid.UUID) -> dict[str, Any]:
        from app.people.models import Profile, ProfileEducation, ProfileExperience, ProfileSkill

        row = await session.get(Profile, profile_id)
        if row is None:
            raise NotFoundError("No such profile.")
        exps = await session.scalars(
            select(ProfileExperience)
            .where(ProfileExperience.profile_id == profile_id)
            .order_by(ProfileExperience.position)
        )
        edus = await session.scalars(
            select(ProfileEducation)
            .where(ProfileEducation.profile_id == profile_id)
            .order_by(ProfileEducation.position)
        )
        skills = await session.scalars(
            select(ProfileSkill)
            .where(ProfileSkill.profile_id == profile_id)
            .order_by(ProfileSkill.position)
        )
        return {
            "row": row,
            "fields": {
                "headline": row.headline,
                "summary": row.summary,
                "years_experience": row.years_experience,
                "seniority": row.seniority,
                "current_title": row.current_title,
                "current_company": row.current_company,
                "location": row.location,
                "country": row.country,
                "work_authorization": row.work_authorization,
                "experiences": [
                    ExperienceData(
                        company=e.company,
                        title=e.title,
                        location=e.location,
                        start_date=e.start_date,
                        end_date=e.end_date,
                        is_current=e.is_current,
                        bullets=list(e.bullets or []),
                    )
                    for e in exps
                ],
                "education": [
                    EducationData(
                        institution=e.institution,
                        degree=e.degree,
                        field=e.field,
                        start_year=e.start_year,
                        end_year=e.end_year,
                    )
                    for e in edus
                ],
                "skills": [SkillData(name=s.name, years=s.years) for s in skills],
            },
        }

    async def get_profile(self, session: AsyncSession, profile_id: uuid.UUID) -> ProfileRecord:
        parts = await self._profile_parts(session, profile_id)
        row = parts["row"]
        return ProfileRecord(
            id=row.id,
            user_id=row.user_id,
            visibility=row.visibility,
            content_hash=row.content_hash,
            created_at=row.created_at,
            updated_at=row.updated_at,
            contact={
                "full_name": row.full_name,
                "email": row.contact_email,
                "phone": row.phone,
                "links": list(row.links or []),
            },
            **parts["fields"],
        )

    async def list_active_preferences(
        self, session: AsyncSession, profile_id: uuid.UUID
    ) -> list[PreferenceRecord]:
        from app.people.models import Preference

        rows = await session.scalars(
            select(Preference)
            .where(Preference.profile_id == profile_id, Preference.active.is_(True))
            .order_by(Preference.created_at, Preference.id)
        )
        prefs = [PreferenceRecord.model_validate(r) for r in rows]
        return sorted(prefs, key=lambda p: 0 if p.kind == "dealbreaker" else 1)

    async def list_blocked_domains(self, session: AsyncSession, profile_id: uuid.UUID) -> list[str]:
        from app.people.models import EmployerBlock

        rows = await session.scalars(
            select(EmployerBlock.company_domain).where(EmployerBlock.profile_id == profile_id)
        )
        return [d.lower() for d in rows]

    async def organization_for_company(
        self, session: AsyncSession, company_id: uuid.UUID
    ) -> uuid.UUID | None:
        # The fixtures have no organizations: the company id stands in for one.
        return company_id

    async def search_profiles(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        query: str | None = None,
        filters: ProfileSearchFilters | None = None,
        limit: int = 50,
    ) -> list[ProfileSearchHit]:
        from app.jobs.models import Company
        from app.people.models import Profile

        company = await session.get(Company, organization_id)
        domain = (company.domain or "").lower() if company else ""
        f = filters or ProfileSearchFilters()
        vector = llm.fake_embedding(query or "")
        rows = await session.execute(
            text(
                "SELECT p.id, 1 - (p.embedding <=> CAST(:q AS vector)) AS sim FROM profiles p "
                "WHERE p.visibility = 'visible' AND NOT EXISTS (SELECT 1 FROM employer_blocks b "
                "WHERE b.profile_id = p.id AND lower(b.company_domain) = :domain) "
                "ORDER BY sim DESC NULLS LAST"
            ),
            {"q": str(vector), "domain": domain},
        )
        hits = []
        for r in rows:
            if r.id in f.exclude_profile_ids:
                continue
            parts = await self._profile_parts(session, r.id)
            view = CompanyProfileView(id=r.id, **parts["fields"])
            row: Profile = parts["row"]
            if f.countries and row.country not in f.countries:
                continue
            if f.seniorities and row.seniority not in f.seniorities:
                continue
            hits.append(ProfileSearchHit(profile=view, score=float(r.sim or 0), vector_score=r.sim))
            if len(hits) >= limit:
                break
        return hits
