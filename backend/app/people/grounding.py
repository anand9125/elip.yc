"""The grounding check: every fact we keep must be traceable to the resume text.

The parser asks the model to copy, never invent. This module does not trust
that. It checks each employer, title, date, school, degree, field, skill and
contact detail against the text, drops what it cannot find, and returns the
reasons so they can be logged and stored.

Matching is on a normalised form (lower case, punctuation as spaces, "&" as
"and") with word boundaries, plus a no-spaces fallback for longer phrases
because PDF extraction sometimes joins words ("Asha RaoSenior").
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.contracts import (
    ContactData,
    EducationData,
    ExperienceData,
    ProfileData,
    Seniority,
    SkillData,
)

# --- what the model returns -----------------------------------------------------
# Close to ProfileData, but dates are strings so the model can say "only a year"
# and we can check them against the text before turning them into dates.


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RawContact(_Strict):
    full_name: str | None
    email: str | None
    phone: str | None
    links: list[str]


class RawExperience(_Strict):
    company: str
    title: str
    location: str | None
    start: str | None = Field(description='"YYYY-MM", "YYYY" or null, as the resume gives it')
    end: str | None = Field(description='"YYYY-MM", "YYYY" or null; null for a current job')
    is_current: bool
    bullets: list[str]


class RawEducation(_Strict):
    institution: str
    degree: str | None
    field: str | None
    start_year: int | None
    end_year: int | None


class RawSkill(_Strict):
    name: str
    years: float | None


class RawResume(_Strict):
    """The parser's structured-output schema."""

    contact: RawContact
    headline: str | None
    summary: str | None
    years_experience: float | None
    seniority: Seniority | None
    current_title: str | None
    current_company: str | None
    location: str | None
    country: str | None = Field(description="ISO 3166-1 alpha-2, upper case")
    work_authorization: str | None
    experiences: list[RawExperience]
    education: list[RawEducation]
    skills: list[RawSkill]


# --- normalising and finding --------------------------------------------------------


@dataclass(frozen=True)
class GroundingDrop:
    field: str  # e.g. "experiences[1].company", "skills"
    value: str
    reason: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


_NON_WORD = re.compile(r"[^0-9a-z+#]+")
_COMPANY_SUFFIXES = re.compile(
    r"\b(inc|incorporated|ltd|limited|llc|llp|plc|gmbh|pvt|private|corp|corporation|co|sa|ag|bv)\b"
)


def normalise(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch)).lower()
    value = value.replace("&", " and ")
    return " ".join(_NON_WORD.sub(" ", value).split())


class SourceText:
    """The resume text, prepared once for many lookups."""

    def __init__(self, text: str) -> None:
        self.raw = text
        self.norm = f" {normalise(text)} "
        self.compact = self.norm.replace(" ", "")
        self.digits = re.sub(r"\D", "", text)
        self.lower = text.lower()
        self.years = {int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", text)}
        self.month_years = _month_years(text)

    def window(self, *phrases: str | None, before: int = 2, after: int = 3) -> SourceText:
        """The lines around every line that names one of ``phrases``.

        Dates and years are checked here, not against the whole resume, so a
        date written for one job cannot be borrowed for another.
        """
        lines = self.raw.split("\n")
        keep: set[int] = set()
        for phrase in phrases:
            norm = normalise(phrase or "")
            if not norm:
                continue
            compact = norm.replace(" ", "")
            for i, line in enumerate(lines):
                line_norm = f" {normalise(line)} "
                if f" {norm} " in line_norm or (
                    len(compact) >= 6 and compact in line_norm.replace(" ", "")
                ):
                    keep.update(range(max(0, i - before), min(len(lines), i + after + 1)))
        return SourceText("\n".join(lines[i] for i in sorted(keep)))

    def contains(self, phrase: str | None) -> bool:
        if not phrase:
            return False
        norm = normalise(phrase)
        if not norm:
            return False
        if f" {norm} " in self.norm:
            return True
        compact = norm.replace(" ", "")
        return len(compact) >= 6 and compact in self.compact

    def contains_company(self, name: str) -> bool:
        if self.contains(name):
            return True
        stripped = " ".join(_COMPANY_SUFFIXES.sub(" ", normalise(name)).split())
        return bool(stripped) and stripped != normalise(name) and self.contains(stripped)

    def overlap(self, passage: str | None) -> float:
        """Share of a passage's words (3+ letters) found in the text."""
        words = [w for w in normalise(passage or "").split() if len(w) >= 3]
        if not words:
            return 1.0
        return sum(f" {w} " in self.norm for w in words) / len(words)


_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
_MONTH_WORD = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_WORD_YEAR = re.compile(_MONTH_WORD + r"\.?,?\s*'?((?:19|20)\d{2})\b", re.I)
_NUM_YEAR = re.compile(r"(?<![\d/.-])(0?[1-9]|1[0-2])\s*[/.-]\s*((?:19|20)\d{2})(?!\d)")
_YEAR_NUM = re.compile(r"(?<!\d)((?:19|20)\d{2})\s*[/.-]\s*(0?[1-9]|1[0-2])(?![\d/.-])")
_CURRENT = re.compile(r"\b(present|current|currently|now|today|ongoing|to date)\b", re.I)


def _month_years(text: str) -> set[tuple[int, int]]:
    found: set[tuple[int, int]] = set()
    for word, year in _WORD_YEAR.findall(text):
        key = word.lower()[:4] if word.lower().startswith("sept") else word.lower()[:3]
        found.add((int(year), _MONTHS[key]))
    for month, year in _NUM_YEAR.findall(text):
        found.add((int(year), int(month)))
    for year, month in _YEAR_NUM.findall(text):
        found.add((int(year), int(month)))
    return found


_DATE = re.compile(r"^\s*((?:19|20)\d{2})(?:\s*-\s*(0?[1-9]|1[0-2]))?(?:-\d{1,2})?\s*$")


def ground_date(
    value: str | None, source: SourceText, where: str, drops: list[GroundingDrop]
) -> date | None:
    """A month-precision date the resume shows, or None. Never guesses a month."""
    if value is None or not value.strip():
        return None
    match = _DATE.match(value)
    if match is None:
        drops.append(GroundingDrop(where, value, "not a YYYY-MM or YYYY date"))
        return None
    year = int(match.group(1))
    if match.group(2) is None:
        reason = (
            "the resume gives only the year, and the profile stores months"
            if year in source.years
            else "the year is not in the resume"
        )
        drops.append(GroundingDrop(where, value, reason))
        return None
    month = int(match.group(2))
    if (year, month) in source.month_years:
        return date(year, month, 1)
    reason = (
        "the resume gives this year but not this month"
        if year in source.years
        else "the date is not in the resume"
    )
    drops.append(GroundingDrop(where, value, reason))
    return None


# --- the check ------------------------------------------------------------------------

MIN_PASSAGE_OVERLAP = 0.6
MAX_BULLETS = 8


def _keep_passage(
    value: str | None, source: SourceText, where: str, drops: list[GroundingDrop]
) -> str | None:
    if not value or not value.strip():
        return None
    share = source.overlap(value)
    if share < MIN_PASSAGE_OVERLAP:
        drops.append(
            GroundingDrop(where, value, f"only {share:.0%} of its words are in the resume")
        )
        return None
    return value.strip()


def _keep_phrase(
    value: str | None, source: SourceText, where: str, drops: list[GroundingDrop]
) -> str | None:
    if not value or not value.strip():
        return None
    if source.contains(value):
        return value.strip()
    drops.append(GroundingDrop(where, value, "not in the resume text"))
    return None


def _contact(raw: RawContact, source: SourceText, drops: list[GroundingDrop]) -> ContactData:
    email = raw.email.strip() if raw.email else None
    if email and email.lower() not in source.lower:
        drops.append(GroundingDrop("contact.email", email, "not in the resume text"))
        email = None
    phone = raw.phone.strip() if raw.phone else None
    if phone:
        digits = re.sub(r"\D", "", phone)
        if len(digits) < 6 or digits not in source.digits:
            drops.append(GroundingDrop("contact.phone", phone, "not in the resume text"))
            phone = None
    links: list[str] = []
    for link in raw.links:
        bare = re.sub(r"^(https?://)?(www\.)?", "", link.strip(), flags=re.I).rstrip("/")
        if bare and bare.lower() in source.lower:
            links.append(link.strip())
        else:
            drops.append(GroundingDrop("contact.links", link, "not in the resume text"))
    return ContactData(
        full_name=_keep_phrase(raw.full_name, source, "contact.full_name", drops),
        email=email,
        phone=phone,
        links=links,
    )


def _experience(
    raw: RawExperience, index: int, source: SourceText, drops: list[GroundingDrop]
) -> ExperienceData | None:
    where = f"experiences[{index}]"
    if not raw.company.strip() or not source.contains_company(raw.company):
        drops.append(
            GroundingDrop(f"{where}.company", raw.company, "employer not in the resume text")
        )
        return None
    if not raw.title.strip() or not source.contains(raw.title):
        drops.append(GroundingDrop(f"{where}.title", raw.title, "title not in the resume text"))
        return None
    near = source.window(raw.company, raw.title)
    start = ground_date(raw.start, near, f"{where}.start_date", drops)
    is_current = raw.is_current
    if is_current and not _CURRENT.search(near.raw):
        drops.append(GroundingDrop(f"{where}.is_current", "true", "the job is not marked present"))
        is_current = False
    end = None if is_current else ground_date(raw.end, near, f"{where}.end_date", drops)
    if start and end and end < start:
        drops.append(GroundingDrop(f"{where}.end_date", str(end), "ends before it starts"))
        end = None
    bullets = [
        kept
        for b, bullet in enumerate(raw.bullets[:MAX_BULLETS])
        if (kept := _keep_passage(bullet, source, f"{where}.bullets[{b}]", drops))
    ]
    location = _keep_location(raw.location, source, f"{where}.location", drops)
    return ExperienceData(
        company=raw.company.strip(),
        title=raw.title.strip(),
        location=location,
        start_date=start,
        end_date=end,
        is_current=is_current,
        bullets=bullets,
    )


def _year(
    value: int | None, source: SourceText, where: str, drops: list[GroundingDrop]
) -> int | None:
    if value is None:
        return None
    if value in source.years and 1950 <= value <= 2100:
        return value
    drops.append(GroundingDrop(where, str(value), "the year is not beside this school"))
    return None


def _education(
    raw: RawEducation, index: int, source: SourceText, drops: list[GroundingDrop]
) -> EducationData | None:
    where = f"education[{index}]"
    if not raw.institution.strip() or not source.contains_company(raw.institution):
        drops.append(
            GroundingDrop(f"{where}.institution", raw.institution, "school not in the resume text")
        )
        return None
    near = source.window(raw.institution, before=1, after=2)
    return EducationData(
        institution=raw.institution.strip(),
        degree=_keep_phrase(raw.degree, near, f"{where}.degree", drops),
        field=_keep_phrase(raw.field, near, f"{where}.field", drops),
        start_year=_year(raw.start_year, near, f"{where}.start_year", drops),
        end_year=_year(raw.end_year, near, f"{where}.end_year", drops),
    )


def _skill_years(value: float | None, source: SourceText) -> bool:
    if value is None:
        return True
    number = f"{value:g}"
    pattern = rf"(?<![\d.]){re.escape(number)}(?:\.0)?\s*\+?\s*(?:yrs?|years?)\b"
    return re.search(pattern, source.lower) is not None


def _skills(raw: list[RawSkill], source: SourceText, drops: list[GroundingDrop]) -> list[SkillData]:
    seen: set[str] = set()
    skills: list[SkillData] = []
    for item in raw:
        name = item.name.strip()
        key = name.lower()
        if not name or key in seen:
            continue
        if not source.contains(name):
            drops.append(GroundingDrop("skills", name, "skill not in the resume text"))
            continue
        years = item.years
        if not _skill_years(years, source):
            drops.append(
                GroundingDrop(f"skills[{name}].years", f"{years:g}", "years not in the resume")
            )
            years = None
        seen.add(key)
        skills.append(SkillData(name=name, years=years))
    return skills


def _keep_location(
    value: str | None, source: SourceText, where: str, drops: list[GroundingDrop]
) -> str | None:
    if not value or not value.strip():
        return None
    first = value.split(",")[0]
    if source.contains(first):
        return value.strip()
    drops.append(GroundingDrop(where, value, "place not in the resume text"))
    return None


_COUNTRY = re.compile(r"^[A-Z]{2}$")


def ground_profile(raw: RawResume, text: str) -> tuple[ProfileData, list[GroundingDrop]]:
    """Check ``raw`` against ``text``. Returns the kept profile and what was dropped."""
    source = SourceText(text)
    drops: list[GroundingDrop] = []

    experiences = [
        exp
        for i, item in enumerate(raw.experiences)
        if (exp := _experience(item, i, source, drops)) is not None
    ]
    education = [
        edu
        for i, item in enumerate(raw.education)
        if (edu := _education(item, i, source, drops)) is not None
    ]

    current_title = _keep_phrase(raw.current_title, source, "current_title", drops)
    current_company = raw.current_company.strip() if raw.current_company else None
    if current_company and not source.contains_company(current_company):
        drops.append(GroundingDrop("current_company", current_company, "not in the resume text"))
        current_company = None
    # The current role must be one we kept and that is marked current.
    current = next((exp for exp in experiences if exp.is_current), None)
    if current is None and (current_title or current_company):
        drops.append(
            GroundingDrop(
                "current_title",
                f"{current_title} at {current_company}",
                "no job in the resume is marked current",
            )
        )
        current_title = current_company = None

    location = _keep_location(raw.location, source, "location", drops)
    country = raw.country.strip().upper() if raw.country else None
    if country and (not _COUNTRY.match(country) or location is None):
        drops.append(GroundingDrop("country", country, "no grounded location to take it from"))
        country = None

    years = raw.years_experience
    if years is not None and not 0 <= years <= 60:
        drops.append(GroundingDrop("years_experience", f"{years:g}", "out of range"))
        years = None
    seniority = raw.seniority
    if not experiences:
        if years:
            drops.append(GroundingDrop("years_experience", f"{years:g}", "no work experience"))
        if seniority:
            drops.append(GroundingDrop("seniority", seniority.value, "no work experience"))
        years, seniority = None, None

    profile = ProfileData(
        contact=_contact(raw.contact, source, drops),
        headline=_keep_passage(raw.headline, source, "headline", drops),
        summary=_keep_passage(raw.summary, source, "summary", drops),
        years_experience=years,
        seniority=seniority,
        current_title=current_title,
        current_company=current_company,
        location=location,
        country=country,
        work_authorization=_keep_passage(
            raw.work_authorization, source, "work_authorization", drops
        ),
        experiences=experiences,
        education=education,
        skills=_skills(raw.skills, source, drops),
    )
    return profile, drops
