"""The digest email: plain text and simple HTML, one block per match."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date

from app.contracts import JobRecord, MatchRecord
from app.core.auth_config import get_auth_settings
from app.core.config import get_settings
from app.core.email import EmailMessage
from app.core.email_layout import (
    Action,
    Block,
    EmailLayout,
    Item,
    Paragraph,
    product_name,
    render_layout,
)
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
    """The one-click address mail apps call (``List-Unsubscribe``, RFC 8058)."""
    return f"{web_origin()}/api/delivery/digest/unsubscribe?token={make_token(profile_id)}"


def unsubscribe_page(profile_id: uuid.UUID) -> str:
    """The footer link: a page in the app that asks to confirm first (L4)."""
    return f"{web_origin()}/unsubscribe?token={make_token(profile_id)}"


def render(
    *,
    digest_id: uuid.UUID,
    profile_id: uuid.UUID,
    to: str,
    name: str | None,
    day: date,
    items: list[DigestItem],
) -> EmailMessage:
    product = product_name(get_settings())
    count = len(items)
    subject = f"{count} new {'match' if count == 1 else 'matches'} for you today"
    unsubscribe = unsubscribe_link(profile_id)
    greeting = f"Good morning{', ' + name.split()[0] if name else ''}."
    intro = f"Here {'is' if count == 1 else 'are'} {count} new {'job' if count == 1 else 'jobs'} worth your time."

    blocks: list[Block] = [Paragraph(intro)]
    for n, item in enumerate(items, start=1):
        m, job = item.match, item.job
        label = LABELS.get(m.label.value if m.label else "", "Match")
        check = one_thing_to_check(m)
        lines = [f"{location(job)} · {label}", f"Why: {strip_citation(m.headline_reason)}"]
        if check:
            # Rule checks already start with "Check: " (matching/dealbreakers.py).
            lines.append(f"Check: {check.removeprefix('Check: ')}")
        blocks.append(
            Item(
                f"{job.title} at {job.company.name}",
                lines,
                link_label="See the match",
                link_url=match_link(m.id),
                number=n,
            )
        )
    html, text = render_layout(
        EmailLayout(
            title=greeting,
            preheader=intro,
            blocks=blocks,
            action=Action("Open your matches", f"{web_origin()}/matches"),
            footer=f"You get this email from {product} each morning when there is something new.",
            footer_link=Action("Stop these emails", unsubscribe_page(profile_id)),
            product_name=product,
        )
    )
    domain = get_settings().email_from.partition("@")[2] or "localhost"
    return EmailMessage(
        to=to,
        subject=subject,
        text=text,
        html=html,
        tags={"kind": "digest", "digest_id": str(digest_id), "date": day.isoformat()},
        headers={
            "Message-ID": f"<digest-{digest_id}@{domain}>",
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
