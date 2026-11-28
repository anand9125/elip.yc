"""Application emails, plain text. Contact details appear only in the email to
the company's members, who received them by the person's own choice."""

from __future__ import annotations

from dataclasses import dataclass

from app.companies.intros.emails import web_origin
from app.core.config import get_settings
from app.core.email import EmailMessage

SIGN = ["", "--", get_settings().public_name]

STATUS_WORDS = {
    "reviewing": "is reviewing your application",
    "interview": "would like to move you to interviews",
    "rejected": "has decided not to go ahead with your application",
    "offer": "has marked your application as an offer",
}


def consent_text(company: str, role_title: str) -> str:
    return (
        f"By applying, you agree that {company} receives the resume you choose and your "
        f"contact details (name, email and phone) for its {role_title} role. They go to "
        f"{company} only, and only for this role. You can withdraw until {company} "
        "opens your application."
    )


@dataclass(frozen=True)
class Mail:
    application_id: str
    company: str
    role_title: str


def _first(name: str | None) -> str:
    return (name or "").strip().split(" ")[0] or "there"


def sent_to_person(m: Mail, to: str, name: str | None) -> EmailMessage:
    text = "\n".join(
        [
            f"Hello {_first(name)},",
            "",
            f"Your application for {m.role_title} at {m.company} was sent.",
            "",
            f"{m.company} now has the resume you chose and your contact details, for this "
            "role only. You can withdraw it until they open it:",
            f"{web_origin()}/applications/{m.application_id}",
            *SIGN,
        ]
    )
    return EmailMessage(
        to=to,
        subject=f"Your application to {m.company} was sent",
        text=text,
        tags={"kind": "application_sent", "application_id": m.application_id},
    )


def received_to_member(m: Mail, to: str, role_id: str) -> EmailMessage:
    text = "\n".join(
        [
            "Hello,",
            "",
            f"Someone applied to your {m.role_title} role.",
            "",
            f"Open it: {web_origin()}/companies/roles/{role_id}/applications/{m.application_id}",
            "",
            "Applying counts as an introduction: the 12 months in the fee terms count "
            "from the application date.",
            *SIGN,
        ]
    )
    return EmailMessage(
        to=to,
        subject=f"New application for {m.role_title}",
        text=text,
        tags={"kind": "application_received", "application_id": m.application_id},
    )


def opened_to_person(m: Mail, to: str, name: str | None) -> EmailMessage:
    text = "\n".join(
        [
            f"Hello {_first(name)},",
            "",
            f"{m.company} opened your application for {m.role_title}.",
            "",
            f"See it: {web_origin()}/applications/{m.application_id}",
            *SIGN,
        ]
    )
    return EmailMessage(
        to=to,
        subject=f"{m.company} opened your application",
        text=text,
        tags={"kind": "application_opened", "application_id": m.application_id},
    )


def status_to_person(m: Mail, to: str, name: str | None, status: str) -> EmailMessage:
    text = "\n".join(
        [
            f"Hello {_first(name)},",
            "",
            f"{m.company} {STATUS_WORDS[status]} for {m.role_title}.",
            "",
            f"See it: {web_origin()}/applications/{m.application_id}",
            *SIGN,
        ]
    )
    return EmailMessage(
        to=to,
        subject=f"An update on your application to {m.company}",
        text=text,
        tags={"kind": "application_status", "application_id": m.application_id},
    )
