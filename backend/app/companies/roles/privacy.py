"""Last line of defence for what a shortlist response may carry.

``CompanyProfileView`` already has no contact fields. People still write
emails, phone numbers and links into a summary or a bullet, and the judge can
quote them, so every string in a shortlist response is scrubbed before it
leaves: emails, phone numbers and links become ``[removed]``.
"""

from __future__ import annotations

import re
from typing import Any

REMOVED = "[removed]"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(
    r"(?i)\b(?:https?://|www\.)\S+"
    r"|\b(?:[a-z0-9-]+\.)+(?:com|in|io|ai|org|net|dev|me|co|app|xyz|so|gg|ly)(?:/\S*)?"
)
# A phone number: ten or more digits with the usual separators.
PHONE = re.compile(r"(?<![\w-])\+?\(?\d(?:[\s().-]*\d){9,14}(?![\w-])")
# Keys whose values are machine values, not text people wrote.
_SKIP = re.compile(r"(^id$|_id$|_at$|_date$|^status$|^label$|^verdict$|^feedback$)")


def scrub_text(text: str) -> str:
    text = EMAIL.sub(REMOVED, text)
    text = URL.sub(REMOVED, text)
    return PHONE.sub(REMOVED, text)


def scrub(value: Any, key: str = "") -> Any:
    if isinstance(value, str):
        return value if _SKIP.search(key) else scrub_text(value)
    if isinstance(value, list):
        return [scrub(v, key) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v, k) for k, v in value.items()}
    return value


# --- what the person said stays with the person ------------------------------------
#
# The match judge writes for the candidate: its reasons cite the person's own
# words (``[preference: "I'd like at least 45 lakhs a year"]``) and its
# to_check lines say "base not stated; you need at least 140k". The company
# side shows the same match, so before it does, the person's words and their
# salary floor are taken out, and anything naming an employer they blocked.

_CITATION = re.compile(r'\s*\[(?P<source>profile|preference|job): "(?P<quote>.*)"\]\s*$', re.S)
_PAY = r"(?:salary|base|pay|compensation|ctc|package|comp)"
_ASK = r"(?:floor|minimum|at least|expect\w*|ask\w*|needs?|wants?|requires?|target\w*|looking for)"
SALARY_ASK = re.compile(
    rf"(?i)\b{_PAY}\b[^.;]{{0,40}}\b{_ASK}\b|\b{_ASK}\b[^.;]{{0,40}}\b{_PAY}\b"
    r"|\byou (?:need|want|asked|said)\b"
)


def _amount_forms(amount: int) -> set[str]:
    forms = {str(amount), f"{amount:,}"}
    # Indian grouping: 45,00,000
    head, tail = str(amount)[:-3], str(amount)[-3:]
    if head:
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        forms.add(",".join(groups) + "," + tail)
    for unit, words in ((100000, ("lakh", "lakhs", "l", "lpa")), (1000, ("k", "thousand"))):
        if amount % unit == 0 or amount >= unit * 10:
            value = amount / unit
            number = f"{value:g}"
            for word in words:
                forms |= {f"{number} {word}", f"{number}{word}"}
    return {f.lower() for f in forms if len(f) >= 3}


def private_terms(preferences: list[Any], blocked_domains: list[str], job_text: str) -> list[str]:
    """Words a company must not see: the person's salary floor in its usual
    spellings (unless the job itself states that number) and blocked employers."""
    job = job_text.lower()
    terms: set[str] = set()
    for pref in preferences:
        value = getattr(pref, "value", None)
        amount = getattr(value, "amount", None)
        if isinstance(amount, int):
            terms |= {t for t in _amount_forms(amount) if t not in job}
    for domain in blocked_domains:
        terms.add(domain.lower())
        stem = domain.lower().split(".")[0]
        if len(stem) >= 4:
            terms.add(stem)
    return sorted(terms)


def _mentions(text: str, terms: list[str]) -> bool:
    low = text.lower()
    return any(re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", low) for t in terms)


def _private_line(text: str, terms: list[str]) -> bool:
    return bool(SALARY_ASK.search(text)) or _mentions(text, terms)


def _without_preference_quote(line: str) -> str | None:
    """Keep profile citations; a preference citation's quote is the person's own
    words, so only the claim is kept."""
    found = _CITATION.search(line)
    if found is None or found["source"] != "preference":
        return line
    claim = line[: found.start()].strip()
    return claim or None


def company_safe(
    *,
    headline_reason: str,
    reasons: list[str],
    gaps: list[str],
    to_check: list[str],
    appeal: str | None,
    preferences: list[Any],
    blocked_domains: list[str],
    job_text: str,
) -> dict[str, Any]:
    """The judge's text, cut to what the company may read."""
    terms = private_terms(preferences, blocked_domains, job_text)
    kept_reasons = []
    for line in reasons:
        if _private_line(line, terms):
            continue
        cleaned = _without_preference_quote(line)
        if cleaned and not _private_line(cleaned, terms):
            kept_reasons.append(cleaned)
    if appeal is not None:
        appeal = _without_preference_quote(appeal)
        if appeal is not None and _private_line(appeal, terms):
            appeal = None
    if _private_line(headline_reason, terms):
        headline_reason = kept_reasons[0] if kept_reasons else "Fits the role."
    return {
        "headline_reason": headline_reason,
        "reasons": kept_reasons,
        "gaps": [g for g in gaps if not _private_line(g, terms)],
        "to_check": [t for t in to_check if not _private_line(t, terms)],
        "appeal": appeal,
    }
