"""Application emails, in the shared layout. Contact details never appear in
them; members open the application in the product."""

from __future__ import annotations

from dataclasses import dataclass

from app.companies.intros.emails import web_origin
from app.core.email import EmailMessage
from app.core.email_layout import Action, EmailLayout, Paragraph, layout_message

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


def _see(application_id: str) -> str:
    """The person's Applications page, opened at this application."""
    return f"{web_origin()}/applications#application-{application_id}"


def sent_to_person(m: Mail, to: str, name: str | None) -> EmailMessage:
    return layout_message(
        EmailLayout(
            title=f"Your application to {m.company} was sent",
            preheader=f"{m.role_title}: you can withdraw it until they open it.",
            blocks=[
                Paragraph(f"Hello {_first(name)},"),
                Paragraph(f"Your application for {m.role_title} at {m.company} was sent."),
                Paragraph(
                    f"{m.company} now has the resume you chose and your contact details, for "
                    "this role only. You can withdraw it until they open it."
                ),
            ],
            action=Action("See your application", _see(m.application_id)),
        ),
        to=to,
        subject=f"Your application to {m.company} was sent",
        tags={"kind": "application_sent", "application_id": m.application_id},
    )


def received_to_member(m: Mail, to: str, role_id: str) -> EmailMessage:
    return layout_message(
        EmailLayout(
            title=f"New application for {m.role_title}",
            preheader="Open it to see their resume and contact details.",
            blocks=[
                Paragraph("Hello,"),
                Paragraph(f"Someone applied to your {m.role_title} role."),
                Paragraph(
                    "Applying counts as an introduction: the 12 months in the fee terms count "
                    "from the application date.",
                    muted=True,
                ),
            ],
            action=Action(
                "Open the application",
                f"{web_origin()}/company/roles/{role_id}?tab=applications",
            ),
        ),
        to=to,
        subject=f"New application for {m.role_title}",
        tags={"kind": "application_received", "application_id": m.application_id},
    )


def opened_to_person(m: Mail, to: str, name: str | None) -> EmailMessage:
    return layout_message(
        EmailLayout(
            title=f"{m.company} opened your application",
            blocks=[
                Paragraph(f"Hello {_first(name)},"),
                Paragraph(f"{m.company} opened your application for {m.role_title}."),
            ],
            action=Action("See your application", _see(m.application_id)),
        ),
        to=to,
        subject=f"{m.company} opened your application",
        tags={"kind": "application_opened", "application_id": m.application_id},
    )


def status_to_person(m: Mail, to: str, name: str | None, status: str) -> EmailMessage:
    return layout_message(
        EmailLayout(
            title=f"An update on your application to {m.company}",
            blocks=[
                Paragraph(f"Hello {_first(name)},"),
                Paragraph(f"{m.company} {STATUS_WORDS[status]} for {m.role_title}."),
            ],
            action=Action("See your application", _see(m.application_id)),
        ),
        to=to,
        subject=f"An update on your application to {m.company}",
        tags={"kind": "application_status", "application_id": m.application_id},
    )
