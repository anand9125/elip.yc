"""The digest email: plain text and simple HTML, one block per match."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date
from html import escape

from app.contracts import JobRecord, MatchRecord
from app.core.auth_config import get_auth_settings
from app.core.config import get_settings
from app.core.email import EmailMessage
from app.delivery.digest.tokens import make_token

LABELS = {"strong_fit": "Strong fit", "fit": "Fit", "stretch": "Stretch"}
WORK_MODES = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On site"}
_CITATION = re.compile(r"\s*\[(?:profile|preference|job):\s*\"[^\"]*\"\]\s*$")


@dataclass(frozen=True)
class DigestItem:
    match: MatchRecord
    job: JobRecord


def strip_citation(text: str) -> str:
    return _CITATION.sub("", text).strip()


def location(job: JobRecord) -> str:
    place = "; ".join(job.locations[:2]) if job.locations else ""
    mode = WORK_MODES.get(job.work_mode.value) if job.work_mode else None
    if place and mode and mode.lower() not in place.lower():
        return f"{place} ({mode})"
    return place or mode or "Location not stated"


def one_thing_to_check(match: MatchRecord) -> str | None:
    if match.to_check:
        return strip_citation(match.to_check[0])
    if match.gaps:
        return strip_citation(match.gaps[0])
    return None


def web_origin() -> str:
    return get_auth_settings().web_origin.rstrip("/")


def match_link(match_id: uuid.UUID) -> str:
    return f"{web_origin()}/matches/{match_id}"


def unsubscribe_link(profile_id: uuid.UUID) -> str:
    return f"{web_origin()}/api/delivery/digest/unsubscribe?token={make_token(profile_id)}"


def render(
    *,
    digest_id: uuid.UUID,
    profile_id: uuid.UUID,
    to: str,
    name: str | None,
    day: date,
    items: list[DigestItem],
) -> EmailMessage:
    product = get_settings().public_name
    count = len(items)
    subject = f"{count} new {'match' if count == 1 else 'matches'} for you today"
    unsubscribe = unsubscribe_link(profile_id)
    greeting = f"Good morning{', ' + name.split()[0] if name else ''}."
    intro = f"Here {'is' if count == 1 else 'are'} {count} new {'job' if count == 1 else 'jobs'} worth your time."

    text_lines = [greeting, "", intro, ""]
    html_blocks: list[str] = []
    for n, item in enumerate(items, start=1):
        m, job = item.match, item.job
        label = LABELS.get(m.label.value if m.label else "", "Match")
        check = one_thing_to_check(m)
        link = match_link(m.id)
        text_lines += [
            f"{n}. {job.title} at {job.company.name}",
            f"   {location(job)} · {label}",
            f"   Why: {strip_citation(m.headline_reason)}",
        ]
        if check:
            text_lines.append(f"   Check: {check}")
        text_lines += [f"   See it: {link}", ""]
        check_html = (
            f'<p style="margin:4px 0;color:#555"><b>Check:</b> {escape(check)}</p>' if check else ""
        )
        html_blocks.append(
            '<div style="margin:0 0 20px">'
            f'<p style="margin:0;font-size:16px"><b>{escape(job.title)}</b> at '
            f"{escape(job.company.name)}</p>"
            f'<p style="margin:2px 0;color:#555">{escape(location(job))} · {escape(label)}</p>'
            f'<p style="margin:4px 0"><b>Why:</b> {escape(strip_citation(m.headline_reason))}</p>'
            f"{check_html}"
            f'<p style="margin:4px 0"><a href="{escape(link)}">See the match</a></p>'
            "</div>"
        )
    text_lines += [
        "--",
        f"You get this email from {product} each morning when there is something new.",
        f"Stop these emails: {unsubscribe}",
    ]
    html = (
        '<!doctype html><html><body style="font-family:Arial,sans-serif;max-width:560px;'
        'margin:0 auto;padding:16px;color:#222;line-height:1.4">'
        f"<p>{escape(greeting)}</p><p>{escape(intro)}</p>"
        + "".join(html_blocks)
        + '<hr style="border:none;border-top:1px solid #ddd">'
        f'<p style="font-size:12px;color:#777">You get this email from {escape(product)} each '
        "morning when there is something new. "
        f'<a href="{escape(unsubscribe)}">Stop these emails</a>.</p></body></html>'
    )
    domain = get_settings().email_from.partition("@")[2] or "localhost"
    return EmailMessage(
        to=to,
        subject=subject,
        text="\n".join(text_lines),
        html=html,
        tags={"kind": "digest", "digest_id": str(digest_id), "date": day.isoformat()},
        headers={
            "Message-ID": f"<digest-{digest_id}@{domain}>",
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
