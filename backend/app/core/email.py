"""Email behind one interface.

Two senders:

* ``ConsoleEmailSender`` (the default) logs the message instead of sending it.
* ``SmtpEmailSender`` sends through any SMTP relay (the transactional provider's
  SMTP endpoint in production).

``EMAIL_PROVIDER=console|smtp`` chooses one; the SMTP connection comes from
``SMTP_HOST``, ``SMTP_PORT``, ``SMTP_USERNAME``, ``SMTP_PASSWORD``,
``SMTP_SECURITY`` (``starttls``, ``ssl`` or ``none``) and ``SMTP_TIMEOUT_SECONDS``.

When ``EMAIL_PROVIDER`` is not set, the console sender is used: the message
(a sign-in code, for example) is in the API log. Tests always get the console
sender.
"""

from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage as MimeMessage
from email.utils import formatdate, make_msgid
from functools import lru_cache
from typing import Protocol

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str | None = None
    sender: str | None = None
    tags: dict[str, str] = field(default_factory=dict)
    # Extra headers, e.g. ``List-Unsubscribe`` or a stable ``Message-ID``.
    headers: dict[str, str] = field(default_factory=dict)


class EmailSendError(RuntimeError):
    """The message could not be handed to the provider. Safe to retry."""


class EmailSender(Protocol):
    async def send(self, message: EmailMessage) -> None: ...


class ConsoleEmailSender:
    """Writes each message to the log and keeps the last ones for tests and dev tools."""

    def __init__(self, default_sender: str, keep: int = 100) -> None:
        self.default_sender = default_sender
        self.keep = keep
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.sent.append(message)
        del self.sent[: -self.keep]
        if get_settings().app_env not in ("development", "test"):
            # Outside a developer's machine the body (sign-in codes, links) and the
            # address are personal data and secrets: log only what kind it was (L3).
            logger.info("email (console)", extra={"kind": message.tags.get("kind", "")})
            return
        logger.info(
            "email (console)",
            extra={
                "to": message.to,
                "from": message.sender or self.default_sender,
                "subject": message.subject,
                "text": message.text,
            },
        )


def header_safe(value: str) -> str:
    """One line: CR, LF and other control characters become spaces (no header injection)."""
    return " ".join("".join(ch if ch >= " " else " " for ch in value).split())


def to_mime(message: EmailMessage, default_sender: str) -> MimeMessage:
    mime = MimeMessage()
    mime["From"] = header_safe(message.sender or default_sender)
    mime["To"] = header_safe(message.to)
    mime["Subject"] = header_safe(message.subject)
    mime["Date"] = formatdate(localtime=False)
    for name, value in message.headers.items():
        mime[header_safe(name)] = header_safe(value)
    if "Message-ID" not in mime:
        mime["Message-ID"] = make_msgid()
    mime.set_content(message.text)
    if message.html is not None:
        mime.add_alternative(message.html, subtype="html")
    return mime


class SmtpEmailSender:
    """Sends over SMTP. Blocking smtplib runs in a thread so the event loop stays free."""

    def __init__(self, settings: Settings, default_sender: str) -> None:
        self.settings = settings
        self.default_sender = default_sender

    def _send_blocking(self, mime: MimeMessage) -> None:
        s = self.settings
        smtp: smtplib.SMTP
        if s.smtp_security == "ssl":
            smtp = smtplib.SMTP_SSL(
                s.smtp_host,
                s.smtp_port,
                timeout=s.smtp_timeout_seconds,
                context=ssl.create_default_context(),
            )
        else:
            smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_seconds)
        with smtp:
            if s.smtp_security == "starttls":
                smtp.starttls(context=ssl.create_default_context())
            if s.smtp_username and s.smtp_password is not None:
                smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
            smtp.send_message(mime)

    async def send(self, message: EmailMessage) -> None:
        mime = to_mime(message, self.default_sender)
        try:
            await asyncio.to_thread(self._send_blocking, mime)
        except (smtplib.SMTPException, OSError) as exc:
            raise EmailSendError(f"SMTP send failed: {type(exc).__name__}: {exc}") from exc
        # No address or subject: a sign-in code is in the subject (L3).
        logger.info("email (smtp)", extra={"kind": message.tags.get("kind", "")})


def make_email_sender(settings: Settings | None = None) -> EmailSender:
    """The sender ``settings`` (default: the app settings) ask for."""
    provider = settings or get_settings()
    default_sender = provider.email_from
    if provider.email_provider == "smtp":
        return SmtpEmailSender(provider, default_sender)
    return ConsoleEmailSender(default_sender=default_sender)


@lru_cache(maxsize=1)
def get_email_sender() -> EmailSender:
    # Tests never send: a real provider set in .env must not reach them. (A test
    # that wants the SMTP sender builds one with make_email_sender.)
    settings = get_settings()
    if settings.app_env == "test":
        return ConsoleEmailSender(default_sender=settings.email_from)
    return make_email_sender()
