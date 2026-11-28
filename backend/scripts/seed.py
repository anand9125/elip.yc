"""Load the fixtures into this session's database and print row counts.

    make seed          (or: uv run python -m scripts.seed)

Safe to run twice: a second run finds everything already there and changes
nothing. Vectors come from the fake embedding provider, whatever
``EMBEDDING_PROVIDER`` is set to, and are stored with the fake model's name so
they are never mistaken for real ones. P1-S2 and P1-S3 replace them.

This is the one place that writes several modules' tables directly; it exists
so that modules can be built against data before the others are finished.
"""

from __future__ import annotations

import asyncio
import json
import mimetypes
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import (
    JobData,
    PreferenceData,
    ProfileData,
    UserRole,
    content_hash,
    job_embedding_text,
    profile_embedding_text,
)
from app.core.auth_models import User
from app.core.config import get_settings
from app.core.db import dispose_engine, session_scope
from app.core.files import FileStore, get_file_store
from app.jobs.models import Company, Job, JobSource
from app.llm import FAKE_EMBEDDING_MODEL, fake_embedding
from app.models import Base
from app.people.extract import extract_resume
from app.people.models import (
    Preference,
    Profile,
    ProfileEducation,
    ProfileExperience,
    ProfileSkill,
    Resume,
)
from app.people.status import ResumeParseStatus

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def load_jobs() -> list[JobData]:
    raw = json.loads((FIXTURES / "jobs" / "jobs.json").read_text())
    return [JobData.model_validate(item) for item in raw]


def load_people() -> list[tuple[dict[str, str], ProfileData, list[PreferenceData]]]:
    index = json.loads((FIXTURES / "resumes" / "index.json").read_text())
    people = []
    for entry in index:
        profile = ProfileData.model_validate_json((FIXTURES / entry["profile_file"]).read_text())
        raw_prefs = json.loads((FIXTURES / entry["preferences_file"]).read_text())
        people.append((entry, profile, [PreferenceData.model_validate(p) for p in raw_prefs]))
    return people


def job_content_hash(job: JobData) -> str:
    return content_hash(job.title, job.description, "|".join(job.locations), job.url)


def profile_content_hash(profile: ProfileData) -> str:
    return content_hash(profile.model_dump_json(exclude={"contact"}))


def _embedding_fields(embedded_text: str) -> dict[str, object]:
    settings = get_settings()
    return {
        "embedding": fake_embedding(embedded_text, settings.embedding_dim),
        "embedding_model": FAKE_EMBEDDING_MODEL,
        "embedding_version": settings.embedding_version,
        "embedding_dim": settings.embedding_dim,
        "embedding_hash": content_hash(embedded_text),
    }


def _apply_job(row: Job, job: JobData, digest: str) -> None:
    row.url = job.url
    row.title = job.title
    row.description = job.description
    row.locations = job.locations
    row.country_codes = job.country_codes
    row.work_mode = job.work_mode
    row.seniority = job.seniority
    row.employment_type = job.employment_type
    row.role_type = job.role_type
    row.salary_min = job.salary_min
    row.salary_max = job.salary_max
    row.salary_currency = job.salary_currency
    row.industry = job.industry
    row.skills = job.skills
    row.summary = job.summary
    row.origin = job.origin
    row.posted_at = job.posted_at
    row.content_hash = digest
    for key, value in _embedding_fields(job_embedding_text(job)).items():
        setattr(row, key, value)


async def seed_jobs(session: AsyncSession) -> None:
    companies = {c.domain: c for c in (await session.scalars(select(Company))).all() if c.domain}
    sources = {(s.kind, s.board_token): s for s in (await session.scalars(select(JobSource))).all()}
    existing = {
        (j.source_id, j.external_id): j
        for j in (await session.scalars(select(Job).where(Job.external_id.is_not(None)))).all()
    }
    now = datetime.now(UTC)
    for job in load_jobs():
        company = companies.get(job.company.domain or "")
        if company is None:
            company = Company(
                name=job.company.name,
                domain=job.company.domain,
                logo_url=job.company.logo_url,
                industry=job.company.industry,
                size=job.company.size,
                is_customer=job.company.is_customer,
            )
            session.add(company)
            await session.flush()
            companies[job.company.domain or ""] = company

        source = sources.get((job.source, job.board_token))
        if source is None:
            source = JobSource(company_id=company.id, kind=job.source, board_token=job.board_token)
            session.add(source)
            await session.flush()
            sources[(job.source, job.board_token)] = source

        digest = job_content_hash(job)
        row = existing.get((source.id, job.external_id))
        if row is None:
            row = Job(
                company_id=company.id,
                source_id=source.id,
                external_id=job.external_id,
                first_seen=now,
                last_seen=now,
            )
            _apply_job(row, job, digest)
            session.add(row)
        elif row.content_hash != digest:
            _apply_job(row, job, digest)  # the fixture changed since the last seed


async def seed_people(session: AsyncSession, files: FileStore) -> None:
    for entry, data, preferences in load_people():
        email = entry["email"].lower()
        user = await session.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            user = User(email=email, name=data.contact.full_name, role=UserRole.CANDIDATE.value)
            session.add(user)
            await session.flush()

        profile = await session.scalar(select(Profile).where(Profile.user_id == user.id))
        if profile is not None:
            continue  # this person is already loaded; leave them exactly as they are

        profile = Profile(
            user_id=user.id,
            full_name=data.contact.full_name,
            contact_email=data.contact.email,
            phone=data.contact.phone,
            links=data.contact.links,
            headline=data.headline,
            summary=data.summary,
            years_experience=data.years_experience,
            seniority=data.seniority,
            current_title=data.current_title,
            current_company=data.current_company,
            location=data.location,
            country=data.country,
            work_authorization=data.work_authorization,
            content_hash=profile_content_hash(data),
            **_embedding_fields(profile_embedding_text(data)),
        )
        session.add(profile)
        await session.flush()

        for position, exp in enumerate(data.experiences):
            session.add(
                ProfileExperience(profile_id=profile.id, position=position, **exp.model_dump())
            )
        for position, edu in enumerate(data.education):
            session.add(
                ProfileEducation(profile_id=profile.id, position=position, **edu.model_dump())
            )
        for position, skill in enumerate(data.skills):
            session.add(
                ProfileSkill(
                    profile_id=profile.id,
                    position=position,
                    name=skill.name,
                    normalized_name=skill.name.strip().lower(),
                    years=skill.years,
                )
            )

        resume_path = FIXTURES / entry["resume_file"]
        content_type = mimetypes.guess_type(resume_path.name)[0]
        raw = resume_path.read_bytes()
        stored = await files.put(
            f"resumes/{profile.id}/{resume_path.name}",
            raw,
            content_type=content_type,
        )
        session.add(
            Resume(
                profile_id=profile.id,
                file_key=stored.key,
                file_name=resume_path.name,
                content_type=content_type,
                size_bytes=stored.size,
                sha256=stored.sha256,
                parsed_json=data.model_dump(mode="json"),
                # The extracted text, as an upload stores it (tailoring reads it).
                parsed_text=extract_resume(raw, resume_path.name).text,
                is_primary=True,
                # Seeded resumes are already parsed; without this they would read "pending".
                parse_status=ResumeParseStatus.DONE.value,
                parsed_at=datetime.now(UTC),
            )
        )
        for pref in preferences:
            session.add(
                Preference(
                    profile_id=profile.id,
                    kind=pref.kind,
                    dimension=pref.dimension,
                    operator=pref.operator,
                    value=pref.model_dump(mode="json")["value"],
                    weight=pref.weight,
                    statement=pref.statement,
                )
            )


async def table_counts(session: AsyncSession) -> dict[str, int]:
    counts = {}
    for table in sorted(Base.metadata.tables):
        counts[table] = int(await session.scalar(text(f'SELECT count(*) FROM "{table}"')) or 0)
    return counts


async def seed(files: FileStore | None = None) -> dict[str, int]:
    """Load every fixture. Returns the row count of every table afterwards."""
    async with session_scope() as session:
        await seed_jobs(session)
        await seed_people(session, files or get_file_store())
    async with session_scope() as session:
        return await table_counts(session)


async def _main() -> None:
    settings = get_settings()
    counts = await seed()
    await dispose_engine()
    print(f"seeded database {settings.database_name}")
    width = max(len(name) for name in counts)
    for name, count in counts.items():
        print(f"  {name:<{width}}  {count:>6}")
    print(f"  {'total':<{width}}  {sum(counts.values()):>6}")


if __name__ == "__main__":
    asyncio.run(_main())
