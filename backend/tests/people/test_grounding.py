from __future__ import annotations

from datetime import date

import pytest

from app.people.extract import extract_resume
from app.people.grounding import RawExperience, SourceText, ground_date, ground_profile
from tests.people.helpers import SLUGS, expected, raw_from_profile, resume_bytes

UNSTATED_WORK_AUTHORIZATION = {
    "kabir-malhotra",
    "vikram-reddy",
    "marcus-johnson",
    "wei-tan",
    "beatriz-santos",
}

TEXT = """Asha Rao
asha@example.com | +91 90000 00101 | Bengaluru, India
Senior Software Engineer | Northwind Payments Pvt Ltd
Bengaluru, India | Jan 2022 – Present
Led the rebuild of the merchant settlement ledger in Go.
Software Engineer | Lakshmi Credit Labs
2018 – 2021
B.Tech, Computer Science | Kaveri Institute of Technology | 2014 – 2018
Skills: Python (8 yrs), Go, PostgreSQL, C++, Node.js
"""


@pytest.mark.parametrize("slug", SLUGS)
def test_a_perfect_reply_keeps_every_fact_on_every_fixture(slug: str) -> None:
    """No false drops: the expected profile is fully traceable to its resume.

    One known exception: five expected profiles give a work authorisation
    ("Brazilian citizen") that their resume never states. Grounding drops it,
    which is the rule working, not a false drop.
    """
    data, name = resume_bytes(slug)
    text = extract_resume(data, name).text
    want = expected(slug)
    got, drops = ground_profile(raw_from_profile(want), text)
    if slug in UNSTATED_WORK_AUTHORIZATION:
        assert [d.field for d in drops] == ["work_authorization"]
        assert want.work_authorization is not None
        assert want.work_authorization.lower() not in text.lower()
        want = want.model_copy(update={"work_authorization": None})
    else:
        assert drops == []
    assert got == want


def _raw(**changes: object):  # type: ignore[no-untyped-def]
    raw = raw_from_profile(expected("asha-rao"))
    return raw.model_copy(update=changes)


def test_invented_employer_and_title_are_dropped() -> None:
    data, name = resume_bytes("asha-rao")
    text = extract_resume(data, name).text
    raw = _raw()
    raw.experiences.append(
        RawExperience(
            company="Google",
            title="Staff Engineer",
            location=None,
            start="2016-01",
            end="2018-06",
            is_current=False,
            bullets=[],
        )
    )
    raw.experiences.append(raw.experiences[0].model_copy(update={"title": "Principal Architect"}))
    got, drops = ground_profile(raw, text)
    assert [e.company for e in got.experiences] == ["Northwind Payments", "Lakshmi Credit Labs"]
    reasons = {(d.field, d.reason) for d in drops}
    assert ("experiences[2].company", "employer not in the resume text") in reasons
    assert ("experiences[3].title", "title not in the resume text") in reasons


def test_dates_are_never_guessed() -> None:
    source = SourceText(TEXT)
    drops: list = []
    assert ground_date("2022-01", source, "x", drops) == date(2022, 1, 1)
    assert ground_date("2022-03", source, "x", drops) is None  # year is there, month is not
    assert ground_date("2018", source, "x", drops) is None  # only a year: no month picked
    assert ground_date("2010-05", source, "x", drops) is None
    assert ground_date("soon", source, "x", drops) is None
    assert [d.reason for d in drops] == [
        "the resume gives this year but not this month",
        "the resume gives only the year, and the profile stores months",
        "the date is not in the resume",
        "not a YYYY-MM or YYYY date",
    ]


@pytest.mark.parametrize(
    ("written", "claim"),
    [
        ("Sept 2019", "2019-09"),
        ("September, 2019", "2019-09"),
        ("09/2019", "2019-09"),
        ("9/2019", "2019-09"),
        ("2019-09", "2019-09"),
        ("2019/09", "2019-09"),
    ],
)
def test_month_formats(written: str, claim: str) -> None:
    assert ground_date(claim, SourceText(f"Worked {written} to now"), "x", []) is not None


def test_company_suffix_and_joined_words() -> None:
    source = SourceText(TEXT + "\nAsha RaoSenior backend engineer")
    assert source.contains_company("Northwind Payments")
    assert source.contains_company("Northwind Payments Pvt Ltd")
    assert source.contains("Node.js")
    assert source.contains("C++")
    assert source.contains("Rao Senior")  # joined by the PDF extractor
    assert not source.contains("Java")  # not a prefix match on "JavaScript"-like text
    assert not source.contains("Go Lang")


def test_skills_years_degrees_and_contact() -> None:
    raw = _raw()
    raw.skills[0].years = 8
    raw.skills.append(raw.skills[0].model_copy(update={"name": "Haskell", "years": None}))
    raw.skills.append(raw.skills[0].model_copy(update={"name": "Go", "years": 12}))
    raw.education[0].degree = "M.Tech"
    raw.education[0].end_year = 2019
    raw.contact.email = "someone@else.com"
    got, drops = ground_profile(raw, TEXT)
    names = [s.name for s in got.skills]
    assert "Haskell" not in names
    assert got.skills[0].years == 8
    go = next(s for s in got.skills if s.name == "Go")
    assert go.years is None  # "12 yrs" is not in the text
    assert got.education[0].degree is None
    assert got.education[0].end_year is None
    assert got.education[0].start_year == 2014
    assert got.contact.email is None
    assert got.contact.phone == "+91 90000 00101"
    assert {d.field for d in drops} >= {"skills", "education[0].degree", "contact.email"}


def test_no_jobs_means_no_seniority_or_years() -> None:
    raw = _raw(experiences=[], current_title=None, current_company=None)
    got, drops = ground_profile(raw, TEXT)
    assert got.seniority is None
    assert got.years_experience is None
    assert {d.field for d in drops} >= {"seniority", "years_experience"}


def test_current_role_must_be_marked_current() -> None:
    text = TEXT.replace("Present", "Dec 2023")
    raw = _raw()
    got, _drops = ground_profile(raw, text)
    assert all(not e.is_current for e in got.experiences)
    assert got.current_title is None
    assert got.current_company is None


def test_invented_summary_is_dropped() -> None:
    raw = _raw(summary="Visionary leader who scaled teams across five continents and IPOs.")
    got, drops = ground_profile(raw, TEXT)
    assert got.summary is None
    assert any(d.field == "summary" for d in drops)
