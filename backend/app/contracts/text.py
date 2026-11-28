"""The compact texts we embed. One definition, so documents and seeds agree.

Embedding a short, dense text searches better and costs less than embedding a
long, noisy description (decision B13).
"""

from __future__ import annotations

import hashlib

from app.contracts.job import JobData
from app.contracts.profile import ProfileData

MAX_SKILLS = 30
MAX_BULLETS_PER_ROLE = 4
MAX_ROLES = 4


def _line(label: str, value: str | None) -> str | None:
    return f"{label}: {value}" if value else None


def job_embedding_text(job: JobData) -> str:
    """Title, company, where and how, skills and the summary."""
    where = ", ".join(job.locations) if job.locations else None
    facts = [
        value.value.replace("_", " ")
        for value in (
            job.seniority,
            job.role_type,
            job.work_mode,
            job.employment_type,
            job.industry,
        )
        if value is not None
    ]
    lines = [
        f"{job.title} at {job.company.name}",
        _line("Location", where),
        _line("About", ", ".join(facts) if facts else None),
        _line("Skills", ", ".join(job.skills[:MAX_SKILLS]) if job.skills else None),
        job.summary or job.description[:1200],
    ]
    return "\n".join(line for line in lines if line)


def profile_embedding_text(profile: ProfileData) -> str:
    """Headline, summary, skills and the most recent roles. No contact details."""
    lines: list[str | None] = [
        profile.headline or profile.current_title,
        _line("Seniority", profile.seniority.value if profile.seniority else None),
        _line("Location", profile.location),
        profile.summary,
        _line("Skills", ", ".join(s.name for s in profile.skills[:MAX_SKILLS]) or None),
    ]
    for exp in profile.experiences[:MAX_ROLES]:
        lines.append(f"{exp.title} at {exp.company}")
        lines.extend(f"- {bullet}" for bullet in exp.bullets[:MAX_BULLETS_PER_ROLE])
    return "\n".join(line for line in lines if line)


def content_hash(*parts: str | None) -> str:
    """SHA-256 over the parts, joined so that ("a", "b") != ("ab", "")."""
    digest = hashlib.sha256()
    for part in parts:
        digest.update((part or "").encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()
