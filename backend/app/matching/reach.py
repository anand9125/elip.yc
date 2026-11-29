"""B25 in code: can this person take this job from where they live?

Where a person can work from is an implicit hard requirement (decision B25).
This module decides it from structured data alone, so retrieval, the rerank
and the judge all apply the same rule:

* **remote** job: reachable when it names no country (the question goes in
  ``to_check``) or names the person's country; unreachable when it names
  only other countries.
* **on-site or hybrid** job: reachable only in a city the person can work
  from (their own city, or one their location rules name; any city of a
  country their location rules name without cities).
  An on-site or hybrid job that names only a country or region is not
  reachable for a person with a home city (B47): "on site, but the posting
  does not say which city".
* **work mode unknown**: a job that names a place is taken to be based there.
  In another country it is unreachable. In another city of the person's
  country it is *probably* unreachable: the judge rules it out unless the
  posting says remote work is possible (``Reach.UNLIKELY``). In the person's
  own city it is reachable, with "work mode not stated" to check.

A person who has said they would relocate (a location preference naming
other places, or an ``other`` rule that says they would move) is not limited
to their own city.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from app.contracts import (
    CompanyProfileView,
    JobData,
    LocationValue,
    PreferenceData,
    PreferenceDimension,
    PreferenceOperator,
    ProfileData,
    WorkMode,
)
from app.matching.dealbreakers import fold


class Reach(StrEnum):
    YES = "yes"  # the person can work from here
    UNCLEAR = "unclear"  # not enough data: kept, with a line in to_check
    UNLIKELY = "unlikely"  # another city of their country, work mode unknown
    NO = "no"  # on site, hybrid or remote somewhere they cannot work from


@dataclass
class ReachResult:
    reach: Reach
    reason: str | None = None  # in the person's terms, for ruled_out_reason
    to_check: str | None = None
    same_city: bool = False

    @property
    def blocks(self) -> bool:
        return self.reach is Reach.NO


@dataclass
class Place:
    """Where one person can work from."""

    country: str | None
    cities: set[str] = field(default_factory=set)  # folded, aliases expanded
    countries_any_city: set[str] = field(default_factory=set)
    relocates: bool = False
    home_city: bool = False  # the profile names a city, not only a country
    label: str = ""  # "Bengaluru, India", for reasons


# Common alternative names. Each key and value is folded; any name in a group
# stands for the whole group.
_CITY_GROUPS: list[set[str]] = [
    {"bengaluru", "bangalore", "blr"},
    {"gurugram", "gurgaon"},
    {"delhi", "new delhi", "delhi ncr", "ncr"},
    {"noida", "greater noida"},
    {"mumbai", "bombay", "navi mumbai", "thane"},
    {"hyderabad", "secunderabad"},
    {"chennai", "madras"},
    {"pune"},
    {"sao paulo", "são paulo"},
    {"london", "greater london"},
    {"berlin"},
    {"singapore"},
    {"lagos"},
    {"austin"},
    {"chicago"},
]
_CITY_ALIAS: dict[str, set[str]] = {}
for _group in _CITY_GROUPS:
    _folded = {fold(name) for name in _group}
    for _name in _folded:
        _CITY_ALIAS[_name] = _folded

# Location strings that name a country or region and no city.
_COUNTRY_WORDS: dict[str, set[str]] = {
    "IN": {"india", "in", "ind"},
    "US": {"united states", "united states of america", "usa", "us", "u.s.", "america"},
    "GB": {"united kingdom", "uk", "gb", "england", "great britain", "scotland", "wales"},
    "DE": {"germany", "deutschland", "de"},
    "SG": {"singapore", "sg"},
    "NG": {"nigeria", "ng"},
    "BR": {"brazil", "brasil", "br"},
}
_REGION_WORDS = {
    "remote",
    "anywhere",
    "worldwide",
    "global",
    "emea",
    "apac",
    "latam",
    "americas",
    "europe",
    "north america",
    "asia",
    "multiple locations",
    "various",
    "flexible",
}
# Which regions a person's country is in, for remote jobs posted to a region.
_REGIONS: dict[str, set[str]] = {
    "emea": {"GB", "DE", "NG"},
    "europe": {"GB", "DE"},
    "eu": {"DE"},
    "africa": {"NG"},
    "apac": {"IN", "SG"},
    "asia": {"IN", "SG"},
    "asia pacific": {"IN", "SG"},
    "southeast asia": {"SG"},
    "sea": {"SG"},
    "latam": {"BR"},
    "south america": {"BR"},
    "americas": {"US", "BR"},
    "north america": {"US"},
    "amer": {"US", "BR"},
}
_RELOCATE = re.compile(r"\b(relocat\w*|move|moving)\b", re.IGNORECASE)
_NO_RELOCATE = re.compile(r"\b(not|no|won'?t|never|don'?t|staying|stay)\b", re.IGNORECASE)
_REMOTE_WORD = re.compile(r"\bremote\b", re.IGNORECASE)
# "Remote" in other languages. A posting whose only location is one of these
# is local to where that language is spoken, not "remote, hires anywhere" (P2-S8).
_FOREIGN_REMOTE: dict[str, set[str]] = {
    "remoto": {"pt", "es", "it"},
    "remota": {"pt", "es", "it"},
    "remotamente": {"pt", "es"},
    "teletrabajo": {"es"},
    "teletrabalho": {"pt"},
    "trabajo remoto": {"es"},
    "trabalho remoto": {"pt"},
    "100% remoto": {"pt", "es"},
    "télétravail": {"fr"},
    "teletravail": {"fr"},
    "à distance": {"fr"},
    "fernarbeit": {"de"},
    "homeoffice": {"de"},
    "mobiles arbeiten": {"de"},
}
# Short, common words, enough to tell the language of a posting apart.
_STOPWORDS: dict[str, set[str]] = {
    "en": {"the", "and", "with", "you", "our", "for", "will", "are", "your", "of", "to", "we"},
    "pt": {"de", "e", "com", "para", "uma", "que", "você", "nosso", "nossa", "são", "não", "os"},
    "es": {"de", "y", "con", "para", "una", "que", "tú", "nuestro", "nuestra", "los", "las", "el"},
    "de": {"und", "der", "die", "das", "mit", "für", "wir", "sie", "ist", "nicht", "eine", "zu"},
    "fr": {"et", "le", "la", "les", "avec", "pour", "une", "nous", "vous", "des", "est", "du"},
    "it": {"e", "il", "la", "con", "per", "una", "che", "noi", "sono", "gli", "del", "della"},
    "nl": {"de", "het", "een", "van", "voor", "je", "wij", "zijn", "niet", "met", "ons", "jouw"},
}
# The languages a person works in: English everywhere, plus their country's own.
_COUNTRY_LANGUAGES: dict[str, set[str]] = {
    "DE": {"de"},
    "BR": {"pt"},
    "FR": {"fr"},
    "ES": {"es"},
    "PT": {"pt"},
    "IT": {"it"},
    "MX": {"es"},
    "AR": {"es"},
    "NL": {"nl"},
}
_LANGUAGE_NAMES = {
    "en": "English",
    "pt": "Portuguese",
    "es": "Spanish",
    "de": "German",
    "fr": "French",
    "it": "Italian",
    "nl": "Dutch",
}


def posting_language(job: JobData) -> str | None:
    """The language a posting is mostly written in, by common words; None when unclear."""
    words = re.findall(r"[a-zà-ÿ]+", f"{job.title} {job.description[:4000]}".lower())
    if len(words) < 30:
        return None
    counts = {lang: sum(w in stop for w in words) for lang, stop in _STOPWORDS.items()}
    best = max(counts, key=lambda k: counts[k])
    if counts[best] < 8:
        return None
    # pt, es and it share many words; the winner must clearly beat English.
    if best != "en" and counts[best] < 1.5 * counts["en"]:
        return None
    return best


def languages_of(country: str | None) -> set[str]:
    return {"en"} | _COUNTRY_LANGUAGES.get((country or "").upper(), set())


def _foreign_remote_only(locations: Sequence[str]) -> set[str] | None:
    """The languages of the locations when every one is a non-English "remote" word."""
    langs: set[str] = set()
    for loc in locations:
        key = fold(loc).strip(" .()")
        if key not in _FOREIGN_REMOTE:
            return None
        langs |= _FOREIGN_REMOTE[key]
    return langs or None


def _expand(city: str) -> set[str]:
    key = fold(city)
    return _CITY_ALIAS.get(key, {key})


def _city_of(location: str | None) -> str | None:
    if not location:
        return None
    first = location.split(",")[0].strip()
    return first or None


def _location_rules(preferences: Iterable[PreferenceData]) -> list[PreferenceData]:
    return [
        p
        for p in preferences
        if p.dimension is PreferenceDimension.LOCATION
        and p.operator is PreferenceOperator.IN
        and isinstance(p.value, LocationValue)
    ]


def _says_relocate(preferences: Iterable[PreferenceData]) -> bool:
    for pref in preferences:
        if pref.dimension is not PreferenceDimension.OTHER:
            continue
        text = f"{pref.statement} {pref.value if isinstance(pref.value, str) else ''}"
        if _RELOCATE.search(text) and not _NO_RELOCATE.search(text):
            return True
    return False


def place_of(
    profile: ProfileData | CompanyProfileView, preferences: Sequence[PreferenceData]
) -> Place:
    country = (profile.country or "").upper() or None
    place = Place(country=country, label=profile.location or (country or ""))
    city = _city_of(profile.location)
    if city and fold(city) not in _COUNTRY_WORDS.get(country or "", set()):
        place.cities |= _expand(city)
        place.home_city = True
    for pref in _location_rules(preferences):
        assert isinstance(pref.value, LocationValue)
        for c in pref.value.cities:
            place.cities |= _expand(c)
        if not pref.value.cities:
            place.countries_any_city |= {c.upper() for c in pref.value.countries}
        elif pref.kind.value == "preference":
            # A soft location preference that names a country next to a city
            # ("Berlin, elsewhere in Germany is okay") accepts the whole country.
            place.countries_any_city |= {c.upper() for c in pref.value.countries}
        others = {c.upper() for c in pref.value.countries} - {country}
        if others and pref.kind.value == "preference":
            place.relocates = True
    place.relocates = place.relocates or _says_relocate(preferences)
    if country == "SG":
        place.countries_any_city.add("SG")  # a city-state: any office is a commute
    return place


def _names_city(location: str) -> bool:
    words = fold(location)
    parts = [p.strip(" -()/") for p in re.split(r"[,;|/()\-–]", words) if p.strip(" -()/")]
    for part in parts:
        if part in _REGION_WORDS:
            continue
        if any(part in names for names in _COUNTRY_WORDS.values()):
            continue
        return True
    return False


def _regions_named(locations: Sequence[str]) -> set[str] | None:
    """The countries the locations' regions cover, when every location is a region (or "remote").

    None when any location names something else (a city, a country), so the
    region alone does not decide.
    """
    covered: set[str] = set()
    named = False
    for loc in locations:
        parts = [p.strip() for p in re.split(r"[,;|/()\-–:]", fold(loc)) if p.strip()]
        for part in parts:
            part = part.removesuffix(" region").removesuffix(" only")
            if part in _REGIONS:
                covered |= _REGIONS[part]
                named = True
            elif part not in ("remote", "anywhere in", "fully remote"):
                return None
    return covered if named else None


def _in_city(place: Place, locations: Sequence[str]) -> bool:
    for loc in locations:
        padded = " " + re.sub(r"[^a-z0-9]+", " ", fold(loc)) + " "
        if any(f" {re.sub(r'[^a-z0-9]+', ' ', c).strip()} " in padded for c in place.cities):
            return True
    return False


def _countries_text(codes: Iterable[str]) -> str:
    return ", ".join(sorted(codes))


def check(place: Place, job: JobData) -> ReachResult:
    """Can a person at ``place`` take ``job``? See the module docstring."""
    if place.relocates or place.country is None:
        return ReachResult(Reach.YES)
    codes = {c.upper() for c in job.country_codes}
    allowed_countries = {place.country} | place.countries_any_city
    mode = job.work_mode
    locations = [loc for loc in job.locations if loc.strip()]
    remote_listed = any(_REMOTE_WORD.search(loc) for loc in locations)
    where = ", ".join(locations[:3]) or _countries_text(codes)

    foreign = _foreign_remote_only(locations)
    if mode is WorkMode.REMOTE or (mode is None and (remote_listed or foreign)):
        regions = _regions_named(locations)
        if not codes:
            # "Remoto" in a Portuguese posting is remote in Brazil, not anywhere (P2-S8).
            spoken = set().union(*(languages_of(c) for c in allowed_countries))
            lang = posting_language(job)
            if lang is not None and lang not in spoken:
                return ReachResult(
                    Reach.NO,
                    reason=f"remote, but the posting is in {_LANGUAGE_NAMES[lang]}"
                    " and does not say it hires where you live",
                )
            if lang is None and foreign is not None and not (foreign & spoken):
                return ReachResult(
                    Reach.NO,
                    reason=f"listed only as {', '.join(locations)}, a local remote job"
                    " that does not say it hires where you live",
                )
        if not codes and regions is not None and not (regions & allowed_countries):
            return ReachResult(
                Reach.NO, reason=f"remote only in {where}, which does not include where you live"
            )
        if not codes:
            return ReachResult(
                Reach.UNCLEAR, to_check="Check that this remote job hires where you live"
            )
        if codes & allowed_countries:
            return ReachResult(Reach.YES, same_city=_in_city(place, locations))
        return ReachResult(
            Reach.NO, reason=f"remote only from {_countries_text(codes)}, not where you live"
        )

    in_country = bool(codes & allowed_countries)
    if codes and not in_country:
        what = "on site" if mode is WorkMode.ONSITE else ("hybrid" if mode else "based")
        return ReachResult(Reach.NO, reason=f"{what} in {where}, and you are not moving")

    if codes & place.countries_any_city:
        to_check = None if mode else "Check the work mode: the posting does not say"
        return ReachResult(Reach.YES, to_check=to_check, same_city=_in_city(place, locations))
    if _in_city(place, locations):
        to_check = None if mode else "Check the work mode: the posting does not say"
        return ReachResult(Reach.YES, to_check=to_check, same_city=True)
    if not locations or not any(_names_city(loc) for loc in locations):
        # B47: on site or hybrid "somewhere in India" is a coin flip on location
        # for someone with a home city who will not move. Set it aside.
        if (
            mode in (WorkMode.ONSITE, WorkMode.HYBRID)
            and place.home_city
            and (locations or codes)
            and not remote_listed
        ):
            what = "on site" if mode is WorkMode.ONSITE else "hybrid"
            return ReachResult(Reach.NO, reason=f"{what}, but the posting does not say which city")
        return ReachResult(Reach.UNCLEAR, to_check="Check which city this job is based in")
    if mode is None:
        return ReachResult(
            Reach.UNLIKELY,
            reason=f"based in {where}, not where you live",
            to_check="Check whether this job can be done from where you live",
        )
    return ReachResult(Reach.NO, reason=f"{mode.value.replace('onsite', 'on site')} in {where}")


def check_pair(
    profile: ProfileData | CompanyProfileView,
    preferences: Sequence[PreferenceData],
    job: JobData,
) -> ReachResult:
    return check(place_of(profile, preferences), job)


def describe(place: Place, result: ReachResult, job: JobData) -> str:
    """One line for the judge: what the code concluded about location, and why."""
    lives = place.label or place.country or "unknown"
    mode = job.work_mode.value if job.work_mode else "not stated"
    head = f"The person lives in {lives}. Job work mode: {mode}."
    if place.relocates:
        return f"{head} The person has said they would relocate."
    verdict = {
        Reach.YES: "The person can work from where this job is.",
        Reach.UNCLEAR: "The data does not say where this job can be done from; keep it if the"
        " posting allows it and ask in to_check.",
        Reach.UNLIKELY: "The job names another city in the person's country and no work mode."
        " Rule it out (B25) unless the posting itself says the person could do it remotely"
        " or from their city.",
        Reach.NO: "The person cannot work from where this job is: rule it out.",
    }[result.reach]
    return f"{head} {verdict}" + (f" ({result.reason})" if result.reason else "")
