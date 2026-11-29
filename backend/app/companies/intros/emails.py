"""The three introduction emails: the request to the person, and one to each
side when the person says yes. In the shared layout; the person's contact
details appear only in the company's acceptance email."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote

from app.companies.intros.tokens import make_token
from app.core.auth_config import get_auth_settings
from app.core.email import EmailMessage
from app.core.email_layout import (
    Action,
    Block,
    Bullets,
    EmailLayout,
    Link,
    Paragraph,
    layout_message,
)

_CITATION = re.compile(r"\s*\[(?:profile|preference|job):\s*\"[^\"]*\"\]")


def strip_citation(text: str) -> str:
    return _CITATION.sub("", text).strip()


def web_origin() -> str:
    return get_auth_settings().web_origin.rstrip("/")


def respond_link(intro_id: uuid.UUID, expires_at: datetime, action: str) -> str:
    token = quote(make_token(intro_id, expires_at), safe="")
    return f"{web_origin()}/introductions/respond?token={token}&action={action}"


def _day(value: datetime) -> str:
    return f"{value.day} {value:%B %Y}"


def _first_name(name: str | None) -> str:
    return (name or "").strip().split(" ")[0] or "there"


@dataclass(frozen=True)
class RequestEmail:
    intro_id: uuid.UUID
    to: str
    person_name: str | None
    company: str
    role_title: str
    reasons: list[str]
    appeal: str | None
    note: str | None
    member_name: str | None
    expires_at: datetime


def request_email(e: RequestEmail) -> EmailMessage:
    blocks: list[Block] = [
        Paragraph(f"Hello {_first_name(e.person_name)},"),
        Paragraph(
            f"{e.company} would like to be introduced to you about their {e.role_title} role."
        ),
    ]
    reasons = [strip_citation(r) for r in e.reasons if strip_citation(r)]
    if reasons:
        blocks.append(Bullets(reasons, heading="Why you were picked"))
    if e.appeal:
        blocks.append(Paragraph(f"Why it might appeal to you: {strip_citation(e.appeal)}"))
    if e.note:
        who = e.member_name or "The hiring team"
        blocks.append(Paragraph(f'A note from {who} at {e.company}: "{e.note}"'))
    blocks += [
        Paragraph(
            f"{e.company} does not have your name, email or phone number. "
            "They get them only if you say yes."
        ),
        Link("Say no", respond_link(e.intro_id, e.expires_at, "decline"), before="Not for you? "),
        Paragraph(
            f"Either link asks you to confirm before anything happens. If you say no, "
            f"{e.company} sees only that you declined, never your reason. This request ends "
            f"on {_day(e.expires_at)} if you do not reply.",
            muted=True,
        ),
    ]
    return layout_message(
        EmailLayout(
            title=f"{e.company} would like to meet you",
            preheader=f"About their {e.role_title} role. You decide; they see nothing until you say yes.",
            blocks=blocks,
            action=Action("Say yes", respond_link(e.intro_id, e.expires_at, "accept")),
        ),
        to=e.to,
        subject=f"{e.company} would like to meet you about {e.role_title}",
        tags={"kind": "introduction_requested", "introduction_id": str(e.intro_id)},
        headers={"Message-ID": f"<intro-request-{e.intro_id}@mail.local>"},
    )


@dataclass(frozen=True)
class AcceptedEmails:
    intro_id: uuid.UUID
    company: str
    role_title: str
    introduced_at: datetime
    person_email: str
    person_name: str | None
    person_contact_email: str | None
    person_phone: str | None
    member_emails: list[str] = field(default_factory=list)
    member_name: str | None = None


def accepted_to_person(e: AcceptedEmails) -> EmailMessage:
    who = e.member_name or f"the hiring team at {e.company}"
    contact = ", ".join(e.member_emails) or "the hiring team"
    return layout_message(
        EmailLayout(
            title=f"You and {e.company} are introduced",
            blocks=[
                Paragraph(f"Hello {_first_name(e.person_name)},"),
                Paragraph(
                    f"You said yes, so you and {e.company} are now introduced about the "
                    f"{e.role_title} role."
                ),
                Paragraph(f"You will hear from {who}. You can also write first: {contact}"),
                Paragraph(
                    f"{e.company} now has your name, email and phone number for this role only.",
                    muted=True,
                ),
            ],
            action=Action("See your introductions", f"{web_origin()}/introductions"),
        ),
        to=e.person_email,
        subject=f"You and {e.company} are introduced",
        tags={"kind": "introduction_accepted", "introduction_id": str(e.intro_id)},
        headers={"Message-ID": f"<intro-accepted-p-{e.intro_id}@mail.local>"},
    )


def accepted_to_company(e: AcceptedEmails, to: str) -> EmailMessage:
    name = e.person_name or "The candidate"
    return layout_message(
        EmailLayout(
            title=f"{name} agreed to meet you",
            preheader=f"About your {e.role_title} role. Their contact details are inside.",
            blocks=[
                Paragraph("Hello,"),
                Paragraph(f"{name} said yes to an introduction about your {e.role_title} role."),
                Bullets(
                    [
                        f"Name: {e.person_name or '(not given)'}",
                        f"Email: {e.person_contact_email or '(not given)'}",
                        f"Phone: {e.person_phone or '(not given)'}",
                    ]
                ),
                Paragraph("They expect to hear from you. These details are for this role only."),
                Paragraph(
                    f"Introduction date: {_day(e.introduced_at)}. The 12 months in the fee "
                    "terms count from this date.",
                    muted=True,
                ),
            ],
            action=Action("Open Introductions", f"{web_origin()}/company/introductions"),
        ),
        to=to,
        subject=f"{name} agreed to meet about {e.role_title}",
        tags={"kind": "introduction_accepted", "introduction_id": str(e.intro_id)},
        headers={"Message-ID": f"<intro-accepted-c-{e.intro_id}-{to}@mail.local>"},
    )
