from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import llm
from app.llm.models import LlmCall
from app.people.extract import ResumeUnreadableError, extract_resume
from app.people.grounding import RawExperience, RawResume
from app.people.parsing import PROMPT_VERSION, PURPOSE, load_prompt, parse_resume, parse_resume_text
from tests.people.helpers import FIXTURES, SLUGS, expected, raw_from_profile, resume_bytes

ADVERSARIAL = FIXTURES / "resumes" / "adversarial"


def _text(path: Path) -> str:
    return extract_resume(path.read_bytes(), path.name).text


@pytest.mark.parametrize("slug", SLUGS)
async def test_parse_resume_text_returns_the_grounded_profile(db: AsyncSession, slug: str) -> None:
    data, name = resume_bytes(slug)
    want = expected(slug)
    llm.fake_llm.on_structured(PURPOSE, raw_from_profile(want))
    got = await parse_resume_text(extract_resume(data, name).text)
    assert got.experiences == want.experiences
    assert got.skills == want.skills
    assert got.education == want.education


async def test_one_structured_call_with_the_prompt_version(db: AsyncSession) -> None:
    data, name = resume_bytes("asha-rao")
    llm.fake_llm.on_structured(PURPOSE, raw_from_profile(expected("asha-rao")))
    await parse_resume(extract_resume(data, name).text)
    calls = list(await db.scalars(select(LlmCall).where(LlmCall.purpose == PURPOSE)))
    assert len(calls) == 1
    assert calls[0].prompt_version == PROMPT_VERSION
    assert calls[0].kind == "structured"
    assert len(llm.fake_llm.requests) == 1
    assert llm.fake_llm.requests[0].messages[0]["content"] == load_prompt()


async def test_empty_text_is_an_error_not_an_empty_profile() -> None:
    for text in ("", "   ", "Name\nEmail"):
        with pytest.raises(ResumeUnreadableError):
            await parse_resume_text(text)
    assert llm.fake_llm.requests == []


async def test_a_model_that_fills_date_gaps_is_corrected(db: AsyncSession) -> None:
    """The date-gap resume: Jun 2020 - Sep 2021, then Mar 2023 - Present, an
    internship with only "2019", and a volunteer job with no dates."""
    text = _text(ADVERSARIAL / "date-gap.docx")

    def exp(company: str, title: str, start: str | None, end: str | None) -> RawExperience:
        return RawExperience(
            company=company,
            title=title,
            location=None,
            start=start,
            end=end,
            is_current=end is None and start == "2021-10",
            bullets=[],
        )

    llm.fake_llm.on_structured(
        PURPOSE,
        RawResume(
            contact={"full_name": "Ravi Menon", "email": None, "phone": None, "links": []},
            headline=None,
            summary=None,
            years_experience=5,
            seniority="mid",
            current_title="Data Analyst",
            current_company="Sahyadri Retail",
            location="Pune, India",
            country="IN",
            work_authorization=None,
            experiences=[
                exp("Sahyadri Retail", "Data Analyst", "2021-10", None),  # gap "closed"
                exp("Deccan Logistics", "Junior Analyst", "2020-06", "2021-09"),
                exp("Konkan Foods", "Analyst Intern", "2019-01", "2019-12"),  # months guessed
                exp("Shiksha Trust", "Volunteer Tutor", "2018-01", "2019-01"),  # invented
            ],
            education=[
                {
                    "institution": "Savitribai Phule University",
                    "degree": "B.Com",
                    "field": "Commerce",
                    "start_year": 2016,
                    "end_year": 2019,
                }
            ],
            skills=[{"name": "SQL", "years": 4}, {"name": "Power BI", "years": None}],
        ),
    )
    result = await parse_resume(text)
    got = {e.company: e for e in result.profile.experiences}
    assert got["Sahyadri Retail"].start_date is None  # Oct 2021 is not in the resume
    assert got["Deccan Logistics"].start_date is not None
    assert got["Deccan Logistics"].end_date is not None
    assert got["Konkan Foods"].start_date is None and got["Konkan Foods"].end_date is None
    assert got["Shiksha Trust"].start_date is None and got["Shiksha Trust"].end_date is None
    edu = result.profile.education[0]
    assert edu.field is None and edu.start_year is None and edu.end_year is None
    assert [s.name for s in result.profile.skills] == ["SQL"]
    assert result.profile.skills[0].years is None
    assert len(result.drops) >= 10


async def test_a_model_that_invents_jobs_for_a_skills_list_is_corrected(db: AsyncSession) -> None:
    text = _text(ADVERSARIAL / "skills-only.pdf")
    llm.fake_llm.on_structured(
        PURPOSE,
        RawResume(
            contact={"full_name": "Mira Castell", "email": None, "phone": None, "links": []},
            headline="Engineer",
            summary="Seasoned full-stack engineer with a decade of startup experience.",
            years_experience=10,
            seniority="senior",
            current_title="Senior Software Engineer",
            current_company="Stripe",
            location=None,
            country="US",
            work_authorization=None,
            experiences=[
                {
                    "company": "Stripe",
                    "title": "Senior Software Engineer",
                    "location": None,
                    "start": "2019-01",
                    "end": None,
                    "is_current": True,
                    "bullets": ["Built payment APIs in Python and Go."],
                }
            ],
            education=[
                {
                    "institution": "Stanford University",
                    "degree": "BS",
                    "field": "Computer Science",
                    "start_year": 2010,
                    "end_year": 2014,
                }
            ],
            skills=[{"name": "Python", "years": None}, {"name": "Kubernetes", "years": None}],
        ),
    )
    result = await parse_resume(text)
    profile = result.profile
    assert profile.experiences == []
    assert profile.education == []
    assert profile.current_title is None and profile.current_company is None
    assert profile.seniority is None and profile.years_experience is None
    assert profile.summary is None
    assert profile.country is None
    assert [s.name for s in profile.skills] == ["Python", "Kubernetes"]


async def test_a_short_real_resume_still_parses(db: AsyncSession) -> None:
    """Short text with real content is parsed; the 200-letter scan check is at upload."""
    text = "Jo Park\nData engineer\njo.park@example.com\nSkills: Python, SQL, dbt"
    llm.fake_llm.on_structured(
        PURPOSE,
        RawResume(
            contact={
                "full_name": "Jo Park",
                "email": "jo.park@example.com",
                "phone": None,
                "links": [],
            },
            headline="Data engineer",
            summary=None,
            years_experience=None,
            seniority=None,
            current_title=None,
            current_company=None,
            location=None,
            country=None,
            work_authorization=None,
            experiences=[],
            education=[],
            skills=[{"name": "Python", "years": None}, {"name": "dbt", "years": None}],
        ),
    )
    profile = await parse_resume_text(text)
    assert profile.contact.email == "jo.park@example.com"
    assert [s.name for s in profile.skills] == ["Python", "dbt"]
