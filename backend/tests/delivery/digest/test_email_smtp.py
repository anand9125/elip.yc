"""The SMTP sender against a local fake SMTP server."""

from __future__ import annotations

from email import message_from_bytes

import pytest

from app.core.config import Settings, get_settings
from app.core.email import (
    ConsoleEmailSender,
    EmailMessage,
    EmailSendError,
    SmtpEmailSender,
    make_email_sender,
)
from tests.delivery.digest.conftest import FakeSmtp


def _settings(**values: object) -> Settings:
    """The app settings with these email values (all email settings live in core.config)."""
    return get_settings().model_copy(update={"email_provider": "console", **values})


def _sender(fake: FakeSmtp) -> SmtpEmailSender:
    settings = _settings(
        email_provider="smtp",
        smtp_host=fake.host,
        smtp_port=fake.port,
        smtp_security="none",
        # The fake server takes no login, whatever .env holds.
        smtp_username=None,
        smtp_password=None,
    )
    sender = make_email_sender(settings)
    assert isinstance(sender, SmtpEmailSender)
    return sender


async def test_smtp_sends_text_html_and_headers(fake_smtp: FakeSmtp) -> None:
    await _sender(fake_smtp).send(
        EmailMessage(
            to="a@x.test",
            subject="Hello",
            text="plain body",
            html="<p>html body</p>",
            headers={"List-Unsubscribe": "<https://x.test/u?t=1>", "Message-ID": "<m1@x.test>"},
        )
    )
    (raw,) = fake_smtp.messages
    mail = message_from_bytes(raw)
    assert mail["To"] == "a@x.test" and mail["Subject"] == "Hello"
    assert mail["List-Unsubscribe"] == "<https://x.test/u?t=1>"
    assert mail["Message-ID"] == "<m1@x.test>"
    parts = {p.get_content_type(): p.get_payload(decode=True) for p in mail.walk()}
    assert b"plain body" in parts["text/plain"] and b"html body" in parts["text/html"]
    assert fake_smtp.envelopes[0][1] == ["<a@x.test>"]


async def test_smtp_refusal_raises_a_retryable_error(fake_smtp: FakeSmtp) -> None:
    fake_smtp.refuse_mail = True
    with pytest.raises(EmailSendError):
        await _sender(fake_smtp).send(EmailMessage(to="a@x.test", subject="s", text="t"))
    assert fake_smtp.messages == []


async def test_nothing_listening_raises_a_retryable_error() -> None:
    settings = _settings(
        email_provider="smtp", smtp_host="127.0.0.1", smtp_port=1, smtp_security="none"
    )
    with pytest.raises(EmailSendError):
        await SmtpEmailSender(settings, "f@x.test").send(
            EmailMessage(to="a@x.test", subject="s", text="t")
        )


def test_console_is_the_default() -> None:
    assert isinstance(make_email_sender(_settings()), ConsoleEmailSender)
