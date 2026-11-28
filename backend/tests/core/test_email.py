from __future__ import annotations

import logging

import pytest

from app.core.email import ConsoleEmailSender, EmailMessage, EmailSender, get_email_sender


async def test_console_sender_logs_and_keeps_messages(caplog: pytest.LogCaptureFixture) -> None:
    sender = ConsoleEmailSender(default_sender="hello@example.test", keep=2)
    with caplog.at_level(logging.INFO, logger="app.core.email"):
        for n in range(3):
            await sender.send(EmailMessage(to="a@example.test", subject=f"s{n}", text=f"code {n}"))
    assert [m.subject for m in sender.sent] == ["s1", "s2"]  # only the last `keep`
    record = caplog.records[-1]
    assert record.__dict__["to"] == "a@example.test"
    assert record.__dict__["text"] == "code 2"
    assert record.__dict__["from"] == "hello@example.test"


def test_configured_sender_satisfies_the_interface() -> None:
    sender: EmailSender = get_email_sender()
    assert isinstance(sender, ConsoleEmailSender)
