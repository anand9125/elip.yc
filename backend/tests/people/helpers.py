"""Shared helpers for the people tests."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from app.contracts import ProfileData
from app.people.grounding import (
    RawContact,
    RawEducation,
    RawExperience,
    RawResume,
    RawSkill,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
INDEX = json.loads((FIXTURES / "resumes" / "index.json").read_text())
SLUGS = [entry["slug"] for entry in INDEX]


def entry(slug: str) -> dict[str, str]:
    return next(e for e in INDEX if e["slug"] == slug)


def resume_bytes(slug: str) -> tuple[bytes, str]:
    path = FIXTURES / entry(slug)["resume_file"]
    return path.read_bytes(), path.name


def expected(slug: str) -> ProfileData:
    return ProfileData.model_validate_json((FIXTURES / entry(slug)["profile_file"]).read_text())


def _month(value: date | None) -> str | None:
    return value.strftime("%Y-%m") if value else None


def raw_from_profile(profile: ProfileData) -> RawResume:
    """What a perfect model would reply for ``profile``."""
    return RawResume(
        contact=RawContact(**profile.contact.model_dump()),
        headline=profile.headline,
        summary=profile.summary,
        years_experience=profile.years_experience,
        seniority=profile.seniority,
        current_title=profile.current_title,
        current_company=profile.current_company,
        location=profile.location,
        country=profile.country,
        work_authorization=profile.work_authorization,
        experiences=[
            RawExperience(
                company=e.company,
                title=e.title,
                location=e.location,
                start=_month(e.start_date),
                end=_month(e.end_date),
                is_current=e.is_current,
                bullets=e.bullets,
            )
            for e in profile.experiences
        ],
        education=[RawEducation(**e.model_dump()) for e in profile.education],
        skills=[RawSkill(**s.model_dump()) for s in profile.skills],
    )
