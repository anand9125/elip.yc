"""The company's email when an admin decides a refund request or a
prior-contact claim (L4). In the shared layout; no candidate contact details."""

from __future__ import annotations

import uuid

from app.companies.intros.emails import web_origin
from app.core.email import EmailMessage
from app.core.email_layout import Action, EmailLayout, Paragraph, layout_message


def hires_link() -> str:
    return f"{web_origin()}/company/hires"


def refund_decided(
    *, to: str, request_id: uuid.UUID, role_title: str, fee: str, approved: bool, reason: str | None
) -> EmailMessage:
    if approved:
        title = f"Refund approved: {role_title}"
        blocks = [
            Paragraph(f"We approved your refund request for the {role_title} hire."),
            Paragraph(
                f"The fee of {fee} is credited back. Your balance on Hires and fees shows it."
            ),
        ]
    else:
        title = f"Refund not approved: {role_title}"
        blocks = [
            Paragraph(f"We could not approve your refund request for the {role_title} hire."),
            Paragraph("The invoice stands. If you think this is wrong, reply to this email."),
        ]
    if reason:
        blocks.append(Paragraph(f"Reason: {reason}"))
    return layout_message(
        EmailLayout(
            title=title,
            preheader="An admin decided your refund request.",
            blocks=blocks,
            action=Action("Open Hires and fees", hires_link()),
        ),
        to=to,
        subject=title,
        tags={"kind": "hire_refund_decided", "refund_request_id": str(request_id)},
    )


def claim_decided(
    *, to: str, claim_id: uuid.UUID, role_title: str, accepted: bool, reason: str | None
) -> EmailMessage:
    if accepted:
        title = f"Prior-contact claim accepted: {role_title}"
        blocks = [
            Paragraph(
                f"We accepted your claim that you were in touch with this person before "
                f"we introduced them for {role_title}."
            ),
            Paragraph("No fee is due if you hire them. A fee already raised for them is reversed."),
        ]
    else:
        title = f"Prior-contact claim not accepted: {role_title}"
        blocks = [
            Paragraph(f"We did not accept your prior-contact claim for {role_title}."),
            Paragraph(
                "The usual fee terms apply to a hire of this person. If you have more "
                "evidence, reply to this email."
            ),
        ]
    if reason:
        blocks.append(Paragraph(f"Reason: {reason}"))
    return layout_message(
        EmailLayout(
            title=title,
            preheader="An admin decided your prior-contact claim.",
            blocks=blocks,
            action=Action("Open Hires and fees", hires_link()),
        ),
        to=to,
        subject=title,
        tags={"kind": "prior_contact_claim_decided", "claim_id": str(claim_id)},
    )
