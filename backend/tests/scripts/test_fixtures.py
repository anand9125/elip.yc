"""The fixtures are valid, complete and spread the way the brief asks."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from app.contracts import JobData, PreferenceDimension, PreferenceKind, Seniority
from scripts.seed import FIXTURES, load_jobs, load_people


def _resume_text(path: Path) -> str:
    if path.suffix == ".pdf":
        text = "\n".join(page.extract_text() for page in PdfReader(str(path)).pages)
    else:
        document = Document(str(path))
        cells = [c.text for t in document.tables for r in t.rows for c in r.cells]
        text = "\n".join([p.text for p in document.paragraphs] + cells)
    return " ".join(text.split())


def test_jobs_are_valid_and_about_300() -> None:
    jobs = load_jobs()
    assert 280 <= len(jobs) <= 320
    keys = {(j.source, j.board_token, j.external_id) for j in jobs}
    assert len(keys) == len(jobs)  # unique on (source, external id)
    for job in jobs:
        assert isinstance(job, JobData)
        assert job.external_id and job.board_token and job.url and job.url.startswith("https://")
        assert len(job.description) >= 600 and "<p>" not in job.description
        assert job.summary and job.skills and job.seniority and job.role_type
        assert job.company.domain and job.company.industry and job.company.size
        assert (job.salary_min is None) == (job.salary_currency is None)


def test_jobs_are_spread_across_functions_levels_modes_and_countries() -> None:
    jobs = load_jobs()
    roles = Counter(j.role_type for j in jobs)
    for role in ("engineering", "design", "product", "data", "sales", "marketing", "operations"):
        assert roles[role] >= 20, role
    assert {j.seniority for j in jobs} == set(Seniority)
    modes = Counter(j.work_mode for j in jobs)
    assert min(modes["remote"], modes["hybrid"], modes["onsite"]) >= 40
    countries = Counter(code for j in jobs for code in j.country_codes)
    assert len(countries) >= 20
    assert countries["IN"] >= 10 and countries["US"] >= 10 and countries["GB"] >= 10
    assert len({j.company.name for j in jobs}) >= 50
    assert {j.source for j in jobs} == {"greenhouse", "lever", "ashby"}
    assert sum(1 for j in jobs if j.salary_min) >= 40


def test_twelve_people_with_resumes_profiles_and_preferences() -> None:
    people = load_people()
    assert len(people) == 12
    formats = Counter(entry["format"] for entry, _, _ in people)
    assert formats == {"pdf": 6, "docx": 6}
    assert len({entry["email"] for entry, _, _ in people}) == 12
    assert len({profile.country for _, profile, _ in people}) >= 6
    early = sum(1 for _, p, _ in people if (p.years_experience or 0) <= 3)
    assert early >= 4 and 12 - early >= 6

    dimensions: Counter[PreferenceDimension] = Counter()
    for entry, profile, preferences in people:
        assert entry["email"].endswith("@example.com")
        assert profile.contact.email == entry["email"]
        assert profile.experiences and profile.education and len(profile.skills) >= 6
        kinds = Counter(p.kind for p in preferences)
        assert kinds[PreferenceKind.DEALBREAKER] >= 1, entry["slug"]
        assert kinds[PreferenceKind.PREFERENCE] >= 2, entry["slug"]
        assert all(p.weight == 1.0 for p in preferences if p.kind is PreferenceKind.DEALBREAKER)
        dimensions.update(p.dimension for p in preferences)
    assert set(dimensions) == set(PreferenceDimension)  # every dimension is exercised


def test_each_resume_file_contains_its_expected_profile() -> None:
    for entry, profile, _ in load_people():
        text = _resume_text(FIXTURES / entry["resume_file"])
        assert profile.contact.full_name and profile.contact.full_name in text, entry["slug"]
        assert entry["email"] in text
        for experience in profile.experiences:
            assert experience.company in text and experience.title in text, entry["slug"]
            for bullet in experience.bullets:
                assert " ".join(bullet.split()) in text, (entry["slug"], bullet[:40])
        for skill in profile.skills:
            assert skill.name in text, (entry["slug"], skill.name)
        for education in profile.education:
            assert education.institution in text, entry["slug"]


def test_index_points_at_real_files() -> None:
    index = json.loads((FIXTURES / "resumes" / "index.json").read_text())
    for entry in index:
        for key in ("resume_file", "profile_file", "preferences_file"):
            assert (FIXTURES / entry[key]).is_file(), entry[key]
