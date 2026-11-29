"""`make seed`: loads everything, and a second run changes nothing."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import PreferenceData
from app.core.files import LocalFileStore
from app.jobs.models import Job
from app.llm import FAKE_EMBEDDING_MODEL, fake_embedding
from app.people.models import Preference, Profile, Resume
from scripts.seed import load_jobs, seed

FINGERPRINT = """
SELECT md5(string_agg(t.id::text || t.updated_at::text, ',' ORDER BY t.id)) FROM {table} t
"""
TABLES = ["users", "profiles", "profile_experiences", "profile_education", "profile_skills",
          "resumes", "preferences", "companies", "job_sources", "jobs"]  # fmt: skip


async def _fingerprints(db: AsyncSession) -> dict[str, str]:
    await db.rollback()
    return {t: str(await db.scalar(text(FINGERPRINT.format(table=t)))) for t in TABLES}


async def test_seed_loads_everything(db: AsyncSession, tmp_path: Path) -> None:
    counts = await seed(LocalFileStore(tmp_path))
    jobs = load_jobs()
    assert counts["jobs"] == len(jobs)
    assert counts["companies"] == len({j.company.domain for j in jobs})
    assert counts["job_sources"] == len({(j.source, j.board_token) for j in jobs})
    assert counts["users"] == counts["profiles"] == counts["resumes"] == 12
    assert counts["preferences"] >= 36 and counts["profile_skills"] >= 72
    assert counts["profile_experiences"] >= 12 and counts["profile_education"] >= 12
    assert counts["llm_calls"] == 0  # seeding makes no gateway calls
    assert len(counts) == 51  # every table is counted (P3-S6: +2, P3-S4: +2, L3: +1, tracker: +1)

    # Every job and profile has a fake vector, labelled as fake.
    assert (
        await db.scalar(select(func.count()).select_from(Job).where(Job.embedding.is_(None))) == 0
    )
    job = (await db.scalars(select(Job).limit(1))).one()
    assert (job.embedding_model, job.embedding_version, job.embedding_dim) == (
        FAKE_EMBEDDING_MODEL,
        "v2",
        768,
    )
    assert len(job.embedding or []) == 768
    assert (
        await db.scalar(
            select(func.count()).select_from(Profile).where(Profile.embedding.is_(None))
        )
        == 0
    )

    # Stored preferences read back as valid contracts.
    for row in (await db.scalars(select(Preference))).all():
        PreferenceData.model_validate(
            {
                k: getattr(row, k)
                for k in ("kind", "dimension", "operator", "value", "weight", "statement")
            }
        )
        assert row.active is True

    # Resume files went through the file store.
    resume = (await db.scalars(select(Resume).limit(1))).one()
    assert resume.is_primary and resume.parsed_json
    assert resume.parse_status == "done" and resume.parsed_at is not None
    # Seeded resumes carry their extracted text, as an upload would (P2-S8).
    texts = (await db.scalars(select(Resume.parsed_text))).all()
    assert len(texts) == 12 and all(t and len(t) > 200 for t in texts)
    assert len(await LocalFileStore(tmp_path).get(resume.file_key)) == resume.size_bytes


async def test_second_seed_changes_nothing(db: AsyncSession, tmp_path: Path) -> None:
    files = LocalFileStore(tmp_path)
    first = await seed(files)
    before = await _fingerprints(db)
    second = await seed(files)
    assert second == first  # same row counts in every table
    assert await _fingerprints(db) == before  # no row was added, removed or updated


async def test_seeded_vectors_support_search(db: AsyncSession, tmp_path: Path) -> None:
    """The fake vectors are good enough to build retrieval against."""
    await seed(LocalFileStore(tmp_path))
    query = fake_embedding("product designer figma prototyping design systems")
    rows = await db.execute(
        select(Job.title, Job.role_type).order_by(Job.embedding.cosine_distance(query)).limit(10)
    )
    roles = [role for _, role in rows]
    assert roles.count("design") >= 6, roles

    hits = await db.scalar(
        text(
            "SELECT count(*) FROM jobs WHERE search_vector @@ websearch_to_tsquery('english', 'kubernetes')"
        )
    )
    assert hits and hits > 0
