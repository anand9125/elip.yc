"""Email behind one interface.

Two senders:

* ``ConsoleEmailSender`` (the default) logs the message instead of sending it.
* ``SmtpEmailSender`` sends through any SMTP relay (the transactional provider's
  SMTP endpoint in production).

``EMAIL_PROVIDER=console|smtp`` chooses one; the SMTP connection comes from
``SMTP_HOST``, ``SMTP_PORT``, ``SMTP_USERNAME``, ``SMTP_PASSWORD``,
``SMTP_SECURITY`` (``starttls``, ``ssl`` or ``none``) and ``SMTP_TIMEOUT_SECONDS``.

In development, when ``EMAIL_PROVIDER`` is not set at all, the sender is the
local mail catcher (decision B45, ``make mail``): SMTP on
``localhost:MAIL_SMTP_PORT`` (1025), no TLS, no login. When the catcher is not
running, the message goes to the console log instead, so nothing is lost.
Tests always get the console sender.
"""

from __future__ import annotations

import asyncio
import logging
import os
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


MAIL_CATCHER_SMTP_PORT = 1025
MAIL_CATCHER_WEB_PORT = 8025


def mail_catcher_ports() -> tuple[int, int]:
    """(SMTP port, web inbox port) of the local mail catcher."""
    smtp = int(os.environ.get("MAIL_SMTP_PORT") or MAIL_CATCHER_SMTP_PORT)
    web = int(os.environ.get("MAIL_WEB_PORT") or MAIL_CATCHER_WEB_PORT)
    return smtp, web


class MailCatcherSender:
    """Development: SMTP to the local mail catcher, falling back to the console.

    The fallback is per message, so starting the catcher later needs no restart.
    """

    def __init__(self, settings: Settings, default_sender: str, port: int) -> None:
        local = settings.model_copy(
            update={
                "smtp_host": "localhost",
                "smtp_port": port,
                "smtp_security": "none",
                "smtp_username": None,
                "smtp_password": None,
                "smtp_timeout_seconds": 5.0,
            }
        )
        self.smtp = SmtpEmailSender(local, default_sender)
        self.console = ConsoleEmailSender(default_sender=default_sender)
        self._warned = False

    async def send(self, message: EmailMessage) -> None:
        try:
            await self.smtp.send(message)
        except EmailSendError as exc:
            if not self._warned:
                self._warned = True
                logger.warning(
                    "mail catcher not reachable; writing emails to the log (start it: make infra)",
                    extra={"error": str(exc)},
                )
            await self.console.send(message)


def make_email_sender(settings: Settings | None = None) -> EmailSender:
    """The sender ``settings`` (default: the app settings) ask for."""
    provider = settings or get_settings()
    default_sender = provider.email_from
    if provider.email_provider == "smtp":
        return SmtpEmailSender(provider, default_sender)
    explicit = "email_provider" in provider.model_fields_set
    if provider.app_env == "development" and not explicit:
        return MailCatcherSender(provider, default_sender, mail_catcher_ports()[0])
    return ConsoleEmailSender(default_sender=default_sender)


@lru_cache(maxsize=1)
def get_email_sender() -> EmailSender:
    return make_email_sender()
