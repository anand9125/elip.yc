"""Shareable wants: what a company may be told a person is looking for (B43).

Derived in code from the person's *active preferences*, never from what they
wrote: the output is a plain fact built from the structured ``value``, and the
``statement`` (the person's own words) is never read here.

The whole policy is this table. One row per (dimension, operator); a row not
in the table is never shared.

=============  ==========  =====================================================
dimension      operator    shared as
=============  ==========  =====================================================
role_type      in          "wants design work" (the kind of work)
work_mode      in          "open to hybrid or remote work"
seniority      in          "aiming for senior or staff roles"
seniority      gte         "aiming for staff level or above"
location       in          "open to working in Bengaluru or India"
industry       in          "interested in healthcare"
role_type      not_in      never (an exclusion is a dealbreaker by another name)
work_mode      not_in      never
seniority      not_in/lte  never
location       not_in      never (where they will not go, or why)
industry       not_in      never (industries they are done with)
salary         any         never (floors and expectations)
company_size   any         never (not in the shareable list)
other          matches     never (free text, often private: reasons for leaving)
=============  ==========  =====================================================

Dealbreakers are never shared *as such*: a dealbreaker ``work_mode in
[remote]`` becomes "open to remote work", the same words a preference gives,
with nothing saying it is a hard rule. Employer blocks are not preferences and
never reach this function.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.contracts import (
    SENIORITY_RANK,
    LocationValue,
    PreferenceData,
    PreferenceDimension,
    PreferenceOperator,
    Seniority,
)

Dim = PreferenceDimension
Op = PreferenceOperator


@dataclass(frozen=True)
class Want:
    """One shareable want. ``id`` is what the explanation cites (``w1``...)."""

    id: str
    dimension: str
    text: str
    # The structured value, to check a role against it in code (never shown).
    values: tuple[str, ...]


def _label(value: str) -> str:
    return value.replace("_", " ")


def _or(items: Sequence[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " or " + items[-1]


def _list(value: Any) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def _role_type(pref: PreferenceData) -> tuple[str, tuple[str, ...]] | None:
    vals = _list(pref.value)
    return (f"wants {_or([_label(v) for v in vals])} work", tuple(vals)) if vals else None


def _work_mode(pref: PreferenceData) -> tuple[str, tuple[str, ...]] | None:
    vals = _list(pref.value)
    return (f"open to {_or(vals)} work", tuple(vals)) if vals else None


def _seniority_in(pref: PreferenceData) -> tuple[str, tuple[str, ...]] | None:
    vals = _list(pref.value)
    return (f"aiming for {_or(vals)} roles", tuple(vals)) if vals else None


def _seniority_gte(pref: PreferenceData) -> tuple[str, tuple[str, ...]] | None:
    if not isinstance(pref.value, str) or pref.value not in Seniority.__members__.values():
        return None
    floor = SENIORITY_RANK[Seniority(pref.value)]
    above = tuple(s.value for s in Seniority if SENIORITY_RANK[s] >= floor)
    return f"aiming for {pref.value} level or above", above


def _location(pref: PreferenceData) -> tuple[str, tuple[str, ...]] | None:
    if not isinstance(pref.value, LocationValue):
        return None
    places = [*pref.value.cities, *pref.value.countries]
    return (
        (f"open to working in {_or(places)}", tuple(p.lower() for p in places)) if places else None
    )


def _industry(pref: PreferenceData) -> tuple[str, tuple[str, ...]] | None:
    vals = _list(pref.value)
    return (f"interested in {_or([_label(v) for v in vals])}", tuple(vals)) if vals else None


Rule = Callable[[PreferenceData], tuple[str, tuple[str, ...]] | None]

# The policy. Anything not here is never shared.
SHAREABLE: dict[tuple[PreferenceDimension, PreferenceOperator], Rule] = {
    (Dim.ROLE_TYPE, Op.IN): _role_type,
    (Dim.WORK_MODE, Op.IN): _work_mode,
    (Dim.SENIORITY, Op.IN): _seniority_in,
    (Dim.SENIORITY, Op.GTE): _seniority_gte,
    (Dim.LOCATION, Op.IN): _location,
    (Dim.INDUSTRY, Op.IN): _industry,
}
NEVER_SHARED = frozenset({Dim.SALARY, Dim.COMPANY_SIZE, Dim.OTHER})


def shareable_wants(preferences: Sequence[PreferenceData]) -> list[Want]:
    """The person's active preferences as plain shareable facts, in a stable order.

    Pass only active preferences (``people.service.list_active_preferences``).
    Duplicates (the same sentence from two rows) are kept once.
    """
    out: list[Want] = []
    seen: set[str] = set()
    ordered = sorted(preferences, key=lambda p: (p.dimension.value, p.operator.value, str(p.value)))
    for pref in ordered:
        if pref.dimension in NEVER_SHARED:
            continue
        rule = SHAREABLE.get((pref.dimension, pref.operator))
        if rule is None:
            continue
        built = rule(pref)
        if built is None or built[0] in seen:
            continue
        seen.add(built[0])
        out.append(Want(f"w{len(out) + 1}", pref.dimension.value, built[0], built[1]))
    return out


# --- does the role give them what they want? (code, for the appeal) -----------------


def _role_places(fields: Any) -> set[str]:
    places = {str(c).lower() for c in (getattr(fields, "country_codes", None) or [])}
    for loc in getattr(fields, "locations", None) or []:
        for part in str(loc).replace("/", ",").split(","):
            if part.strip():
                places.add(part.strip().lower())
    return places


def satisfied(want: Want, fields: Any) -> str | None:
    """A plain sentence when the role's structured fields meet the want, else None.

    ``fields`` is the role's ``RoleFields``. Only structured values are compared;
    nothing is inferred from the description.
    """

    def val(name: str) -> str | None:
        raw = getattr(fields, name, None)
        return None if raw is None else str(getattr(raw, "value", raw))

    if want.dimension == Dim.WORK_MODE.value and val("work_mode") in want.values:
        return f"The role is {val('work_mode')}, and they are {want.text}."
    if want.dimension == Dim.SENIORITY.value and val("seniority") in want.values:
        return f"The role is {val('seniority')} level, and they are {want.text}."
    if want.dimension == Dim.ROLE_TYPE.value and val("role_type") in want.values:
        return f"It is {_label(val('role_type') or '')} work, which they want."
    if want.dimension == Dim.INDUSTRY.value and val("industry") in want.values:
        return f"The company is in {_label(val('industry') or '')}, which they are interested in."
    if want.dimension == Dim.LOCATION.value:
        shared = sorted(_role_places(fields) & set(want.values))
        if shared:
            return f"The role is in a place they are open to working in ({shared[0].title() if len(shared[0]) > 2 else shared[0].upper()})."
    return None
