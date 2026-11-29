"""L1: the shared email layout, the development mail-catcher sender and its fallback."""

from __future__ import annotations

import asyncio
import email
from email import policy

import pytest

from app.core.config import Settings
from app.core.email import (
    ConsoleEmailSender,
    MailCatcherSender,
    SmtpEmailSender,
    make_email_sender,
)
from app.core.email_layout import (
    Action,
    Code,
    EmailLayout,
    Item,
    Paragraph,
    layout_message,
    product_name,
    render_layout,
)


def _layout() -> EmailLayout:
    return EmailLayout(
        title="Your sign-in code",
        preheader="It expires soon",
        blocks=[
            Paragraph("Enter this <code>:"),
            Code("123456"),
            Item("Engineer at Acme", ["Remote · Fit"], "See the match", "https://x.test/m/1", 1),
        ],
        action=Action("Open", "https://x.test/sign-in"),
        footer="Ignore it if you did not ask.",
        footer_link=Action("Stop these emails", "https://x.test/stop"),
        product_name="Kith",
    )


def test_layout_has_html_and_a_text_alternative_that_say_the_same() -> None:
    html, text = render_layout(_layout())
    assert html.startswith("<!doctype html>")
    assert "prefers-color-scheme: dark" in html and 'name="color-scheme"' in html
    assert "Enter this &lt;code&gt;:" in html  # escaped
    for part in ("123456", "Engineer at Acme", "https://x.test/sign-in", "https://x.test/stop"):
        assert part in html and part in text
    assert "1. Engineer at Acme" in text and "   See it: https://x.test/m/1" in text
    assert "Kith" in html and "Kith" in text
    assert "<div" not in text and "Enter this <code>:" in text


def test_product_name_comes_from_config() -> None:
    assert product_name(Settings(public_name="Somename")) == "Somename"


def test_layout_message_carries_both_parts() -> None:
    msg = layout_message(_layout(), to="a@example.org", subject="s", tags={"kind": "k"})
    assert msg.html and msg.text and msg.tags == {"kind": "k"}


def test_development_without_a_provider_uses_the_mail_catcher() -> None:
    sender = make_email_sender(Settings(app_env="development"))
    assert isinstance(sender, MailCatcherSender)
    assert sender.smtp.settings.smtp_host == "localhost"
    assert sender.smtp.settings.smtp_security == "none"


def test_an_explicit_provider_wins_and_tests_use_the_console() -> None:
    assert isinstance(
        make_email_sender(Settings(app_env="development", email_provider="console")),
        ConsoleEmailSender,
    )
    assert isinstance(
        make_email_sender(Settings(app_env="development", email_provider="smtp")),
        SmtpEmailSender,
    )
    assert isinstance(make_email_sender(Settings(app_env="test")), ConsoleEmailSender)


async def test_falls_back_to_the_console_when_the_catcher_is_down() -> None:
    sender = MailCatcherSender(Settings(app_env="development"), "from@example.org", port=1)
    await sender.send(layout_message(_layout(), to="a@example.org", subject="hello"))
    assert [m.subject for m in sender.console.sent] == ["hello"]


async def test_sends_html_and_text_to_a_running_catcher() -> None:
    received: list[bytes] = []

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def say(line: str) -> None:
            writer.write((line + "\r\n").encode())

        say("220 fake")
        await writer.drain()
        data = False
        body = b""
        while line := await reader.readline():
            if data:
                if line == b".\r\n":
                    received.append(body)
                    data = False
                    say("250 ok")
                else:
                    body += line
            elif line.upper().startswith(b"DATA"):
                data = True
                say("354 go")
            elif line.upper().startswith(b"QUIT"):
                say("221 bye")
                await writer.drain()
                break
            elif line.upper().startswith(b"EHLO"):
                say("250 fake")
            else:
                say("250 ok")
            await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        sender = MailCatcherSender(Settings(app_env="development"), "from@example.org", port=port)
        await sender.send(layout_message(_layout(), to="a@example.org", subject="hello"))
    assert sender.console.sent == []
    parsed = email.message_from_bytes(received[0], policy=policy.default)
    types = [p.get_content_type() for p in parsed.walk()]
    assert "text/plain" in types and "text/html" in types


@pytest.mark.parametrize(("env", "flag", "expected"), [
    ("development", None, False),
    ("development", "true", True),
    ("production", None, True),
    ("production", "false", False),
])  # fmt: skip
def test_job_refresh_is_off_in_development_unless_asked(
    monkeypatch: pytest.MonkeyPatch, env: str, flag: str | None, expected: bool
) -> None:
    from app.core.worker import job_refresh_enabled

    if flag is None:
        monkeypatch.delenv("JOBS_REFRESH_ENABLED", raising=False)
    else:
        monkeypatch.setenv("JOBS_REFRESH_ENABLED", flag)
    assert job_refresh_enabled(Settings(app_env=env)) is expected  # type: ignore[arg-type]


async def test_the_sign_in_code_email_uses_the_layout(db: object) -> None:
    from app.core import auth_codes
    from app.core.db import get_sessionmaker
    from app.core.email import get_email_sender

    sender = get_email_sender()
    assert isinstance(sender, ConsoleEmailSender)
    async with get_sessionmaker()() as session:
        await auth_codes.request_code(session, "layout@example.org", ip_address=None)
    msg = sender.sent[-1]
    assert msg.html and "/sign-in" in msg.html and "/sign-in" in msg.text
    assert "sign-in code" in msg.subject
