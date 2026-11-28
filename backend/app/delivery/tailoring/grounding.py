"""The grounding check for tailoring edits, in code, after the model replies.

An edit may change wording and emphasis. It may not add a fact. Each rule
below drops the edit (whole) and says why; the rest are kept:

* ``before_not_found``: ``before`` is not text in the profile (summary or a
  bullet). The final resume is built from the profile, so an edit that does
  not point at profile text could not be applied either.
* ``no_change``: ``after`` says the same as ``before`` once case and
  punctuation are ignored, or a skills edit keeps the same order.
* ``new_number``: a number (digits or a number word), year or month in
  ``after`` that is in neither ``before`` nor the profile or resume.
* ``new_name``: a capitalised name, an acronym, a degree or a job-title word
  in ``after`` that the profile and resume do not contain. This catches
  invented employers, titles, schools and degrees.
* ``new_skill``: ``after`` names a skill or tool (from the job's skills or a
  built-in list of common tools) the profile and resume do not contain.
* ``gap``: ``after`` uses a specific word from one of the match's gaps that
  the profile and resume do not contain. Gaps stay gaps.
* ``skills_changed``: a skills edit that adds or removes a skill instead of
  only reordering.

The comparison is lexical: lower case, punctuation as spaces, ``&`` as
``and``, whole words. That makes it strict on purpose; a paraphrase that
introduces a new proper noun is dropped even when it is harmless.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.contracts import JobData, ProfileData
from app.delivery.tailoring.schemas import DroppedEdit, RawEdit, TailoredEdit

logger = logging.getLogger(__name__)

_SPLIT = re.compile(r"[^a-z0-9+#]+")
_WORD_RAW = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#'’.\-]*")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def _wordset(text: str) -> frozenset[str]:
    return frozenset(text.split())


NUMBER_WORDS = _wordset(
    "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty "
    "ninety hundred hundreds thousand thousands million millions billion billions dozen "
    "dozens double doubled doubling triple tripled tripling twice thrice half halved "
    "quadrupled tenfold"
)
MONTHS = _wordset(
    "january february march april may june july august september october november december "
    "jan feb mar apr jun jul aug sep sept oct nov dec"
)
DEGREE_WORDS = _wordset(
    "bachelor bachelors bachelor's master masters master's mba phd ph.d doctorate doctoral "
    "degree diploma bsc msc b.tech m.tech btech mtech b.e m.e bca mca"
)
TITLE_WORDS = _wordset(
    "senior principal staff director manager head vp chief cto ceo cfo coo founder "
    "co-founder architect supervisor"
)
# Common tools, so a tool that the job does not list is still caught.
COMMON_TOOLS = _wordset(
    """
    python java javascript typescript go golang rust ruby php scala kotlin swift c++ c# r
    sql postgresql postgres mysql mongodb redis kafka spark hadoop airflow dbt snowflake
    bigquery redshift databricks tableau looker power bi excel salesforce hubspot sap
    aws gcp azure kubernetes docker terraform ansible jenkins git linux react angular vue
    node.js django flask fastapi spring graphql pytorch tensorflow scikit-learn pandas
    numpy llm figma jira workday greenhouse lever zendesk shopify netsuite quickbooks
    """
)
# Words that say nothing about the person; they never trigger the gap rule.
GAP_STOPWORDS = _wordset(
    """
    the and for with that this from have has had not any are was were been being into
    over under than then them they their there what when where which while will would
    could should also only more most some such very much many other about across after
    before experience experienced years year required requires requirement requirements
    knowledge skill skills familiarity familiar background profile mentions mentioned
    stated missing lacks lack listed evidence role asks wants job work working strong
    no none nothing clear clearly direct directly prior previous hands-on hands level
    exposure shown show shows does doesn't isn't is be an a of to in on at by or as it
    its you your our
    """
)


def norm(text: str | None) -> str:
    """Lower case, ``&`` as ``and``, punctuation as single spaces."""
    if not text:
        return ""
    lowered = text.lower().replace("&", " and ").replace("’", "'")
    return " ".join(w for w in _SPLIT.split(lowered) if w)


def words(text: str | None) -> set[str]:
    return set(norm(text).split())


def contains_phrase(haystack_norm: str, phrase: str) -> bool:
    """Whole-word phrase match on normalised text."""
    needle = norm(phrase)
    if not needle:
        return False
    return f" {needle} " in f" {haystack_norm} "


def numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in _NUMBER.findall(text)}


def profile_text(profile: ProfileData) -> str:
    """Every word of the profile, one field per line."""
    lines = [
        profile.headline or "",
        profile.summary or "",
        profile.current_title or "",
        profile.current_company or "",
        profile.location or "",
        profile.work_authorization or "",
    ]
    for exp in profile.experiences:
        lines.append(f"{exp.title} {exp.company} {exp.location or ''}")
        for value in (exp.start_date, exp.end_date):
            if value:
                lines.append(value.strftime("%B %Y %b"))
        lines.extend(exp.bullets)
    for edu in profile.education:
        lines.append(" ".join(str(v) for v in edu.model_dump().values() if v is not None))
    for skill in profile.skills:
        lines.append(skill.name + (f" {skill.years:g} years" if skill.years is not None else ""))
    if profile.years_experience is not None:
        lines.append(f"{profile.years_experience:g} years")
    return "\n".join(lines)


def _span_regex(before: str) -> re.Pattern[str] | None:
    """A regex that finds ``before`` in raw text, ignoring case and punctuation."""
    tokens = norm(before).split()
    if not tokens:
        return None
    parts = ["(?:and|&)" if t == "and" else re.escape(t) for t in tokens]
    body = r"[^A-Za-z0-9+#]*".join(parts)
    return re.compile(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])[.!?]*", re.IGNORECASE)


def find_span(field_text: str, before: str) -> str | None:
    """The exact substring of ``field_text`` that ``before`` refers to, or None."""
    pattern = _span_regex(before)
    found = pattern.search(field_text) if pattern is not None else None
    return None if found is None else found.group(0)


@dataclass
class Sources:
    """The text an edit may draw on, prepared once per draft."""

    profile: ProfileData
    resume_text: str
    job: JobData
    gaps: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        raw = f"{self.resume_text}\n{profile_text(self.profile)}"
        self.raw = raw
        self.norm = norm(raw)
        self.words = set(self.norm.split())
        self.numbers = numbers(raw)
        self.skill_terms = {norm(s) for s in self.job.skills} | {norm(t) for t in COMMON_TOOLS}
        self.skill_terms.discard("")
        gap_words: set[str] = set()
        for gap in self.gaps:
            for w in words(gap):
                if len(w) >= 4 and w not in GAP_STOPWORDS and w not in self.words:
                    gap_words.add(w)
        self.gap_words = gap_words


def _capitalised_names(text: str) -> list[str]:
    """Capitalised words not at the start of a sentence, and acronyms anywhere."""
    found: list[str] = []
    sentence_start = True
    for match in _WORD_RAW.finditer(text):
        token = match.group(0).strip(".'’-")
        prefix = text[: match.start()].rstrip()
        if prefix == "" or prefix[-1] in ".!?:;•-–—(\n":
            sentence_start = True
        if token and token != "I":
            is_acronym = len(token) >= 2 and sum(c.isupper() for c in token) >= 2
            is_capital = token[0].isupper()
            if is_acronym or (is_capital and not sentence_start):
                found.append(token)
        sentence_start = False
    return found


def check_after(after: str, before: str, src: Sources) -> tuple[str, str] | None:
    """The first rule ``after`` breaks, as (rule, explanation), or None."""
    allowed_words = src.words | words(before)
    allowed_norm = f"{src.norm} {norm(before)}"
    allowed_numbers = src.numbers | numbers(before)
    after_words = words(after)

    new_numbers = sorted(numbers(after) - allowed_numbers)
    if new_numbers:
        return "new_number", f"number not in the profile: {', '.join(new_numbers)}"
    new_number_words = sorted((after_words & NUMBER_WORDS) - allowed_words)
    if new_number_words:
        return "new_number", f"number not in the profile: {', '.join(new_number_words)}"
    new_months = sorted((after_words & MONTHS) - allowed_words)
    if new_months:
        return "new_number", f"date not in the profile: {', '.join(new_months)}"

    for term in sorted(src.skill_terms, key=len, reverse=True):
        if contains_phrase(norm(after), term) and not contains_phrase(allowed_norm, term):
            return "new_skill", f"skill or tool the profile does not have: {term}"

    for name in _capitalised_names(after):
        if not words(name) <= allowed_words:
            return "new_name", f"name not in the profile: {name}"
    for w in sorted((after_words & (DEGREE_WORDS | TITLE_WORDS)) - allowed_words):
        return "new_name", f"degree or title not in the profile: {w}"

    gap_hits = sorted(after_words & src.gap_words)
    if gap_hits:
        return "gap", f"claims what the match lists as a gap: {', '.join(gap_hits)}"
    return None


def _split_skills(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[,;\n•|]+", text) if s.strip()]


def _check_skills(edit: RawEdit, profile: ProfileData) -> tuple[TailoredEdit | None, str, str]:
    current = [s.name for s in profile.skills]
    proposed = _split_skills(edit.after)
    if not current:
        return None, "before_not_found", "the profile has no skills to reorder"
    by_norm = {norm(name): name for name in current}
    if sorted(by_norm) != sorted({norm(p) for p in proposed}) or len(proposed) != len(by_norm):
        added = sorted({norm(p) for p in proposed} - set(by_norm))
        removed = sorted(set(by_norm) - {norm(p) for p in proposed})
        detail = "; ".join(
            part
            for part in (
                f"added {', '.join(added)}" if added else "",
                f"removed {', '.join(removed)}" if removed else "",
            )
            if part
        )
        return None, "skills_changed", f"a skills edit may only reorder ({detail or 'duplicates'})"
    ordered = [by_norm[norm(p)] for p in proposed]
    if ordered == current:
        return None, "no_change", "the order is unchanged"
    edit_out = TailoredEdit(
        section="skills", before=", ".join(current), after=", ".join(ordered), reason=edit.reason
    )
    return edit_out, "", ""


def _keep_end(span: str, after: str) -> str:
    """Keep the sentence's closing punctuation when ``after`` drops it."""
    after = after.strip()
    tail = span[len(span.rstrip(".!?")) :]
    if tail and after and after[-1] not in ".!?":
        after += tail
    return after


def _locate(edit: RawEdit, profile: ProfileData) -> TailoredEdit | None:
    """Point the edit at real profile text, or None when ``before`` is not there."""
    if edit.section == "summary":
        span = find_span(profile.summary or "", edit.before)
        if span is None:
            return None
        return TailoredEdit(
            section="summary", before=span, after=_keep_end(span, edit.after), reason=edit.reason
        )
    candidates: list[tuple[int, int]] = []
    i, j = edit.experience_index, edit.bullet_index
    if (
        i is not None
        and j is not None
        and 0 <= i < len(profile.experiences)
        and 0 <= j < len(profile.experiences[i].bullets)
    ):
        candidates.append((i, j))
    candidates.extend(
        (ei, bi)
        for ei, exp in enumerate(profile.experiences)
        for bi in range(len(exp.bullets))
        if (ei, bi) not in candidates
    )
    for ei, bi in candidates:
        span = find_span(profile.experiences[ei].bullets[bi], edit.before)
        if span is not None:
            return TailoredEdit(
                section="experience",
                experience_index=ei,
                bullet_index=bi,
                before=span,
                after=_keep_end(span, edit.after),
                reason=edit.reason,
            )
    return None


def ground_edits(
    raw_edits: Iterable[RawEdit],
    *,
    profile: ProfileData,
    resume_text: str,
    job: JobData,
    gaps: Iterable[str] = (),
) -> tuple[list[TailoredEdit], list[DroppedEdit]]:
    """Keep the edits that pass every rule; return the others with the reason."""
    src = Sources(profile, resume_text, job, list(gaps))
    kept: list[TailoredEdit] = []
    dropped: list[DroppedEdit] = []
    seen_targets: set[tuple[str, int | None, int | None, str]] = set()

    def drop(edit: RawEdit, rule: str, why: str) -> None:
        dropped.append(
            DroppedEdit(
                section=edit.section, before=edit.before, after=edit.after, reason=why, rule=rule
            )
        )
        logger.info(
            "tailoring edit dropped",
            extra={"rule": rule, "why": why, "section": edit.section, "after": edit.after[:300]},
        )

    for edit in raw_edits:
        if not edit.after.strip():
            drop(edit, "no_change", "the new text is empty")
            continue
        if edit.section == "skills":
            out, rule, why = _check_skills(edit, profile)
            if out is None:
                drop(edit, rule, why)
                continue
        else:
            located = _locate(edit, profile)
            if located is None:
                drop(edit, "before_not_found", "the text being replaced is not in the profile")
                continue
            if norm(located.before) == norm(located.after):
                drop(edit, "no_change", "the new text says the same as the old")
                continue
            broken = check_after(located.after, located.before, src)
            if broken is not None:
                drop(edit, *broken)
                continue
            out = located
        target = (out.section, out.experience_index, out.bullet_index, norm(out.before))
        if target in seen_targets:
            drop(edit, "duplicate", "another edit already changes this text")
            continue
        seen_targets.add(target)
        kept.append(out)
    return kept, dropped
