"""Email behind one interface.

Two senders:

* ``ConsoleEmailSender`` (the default) logs the message instead of sending it.
* ``SmtpEmailSender`` sends through any SMTP relay (the transactional provider's
  SMTP endpoint in production).

``EMAIL_PROVIDER=console|smtp`` chooses one; the SMTP connection comes from
``SMTP_HOST``, ``SMTP_PORT``, ``SMTP_USERNAME``, ``SMTP_PASSWORD``,
``SMTP_SECURITY`` (``starttls``, ``ssl`` or ``none``) and ``SMTP_TIMEOUT_SECONDS``.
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
from typing import Literal, Protocol

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import ENV_FILES, get_settings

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
        logger.info(
            "email (console)",
            extra={
                "to": message.to,
                "from": message.sender or self.default_sender,
                "subject": message.subject,
                "text": message.text,
            },
        )


class EmailProviderSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILES, env_file_encoding="utf-8", extra="ignore")

    email_provider: Literal["console", "smtp"] = "console"
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_timeout_seconds: float = 20.0


def to_mime(message: EmailMessage, default_sender: str) -> MimeMessage:
    mime = MimeMessage()
    mime["From"] = message.sender or default_sender
    mime["To"] = message.to
    mime["Subject"] = message.subject
    mime["Date"] = formatdate(localtime=False)
    for name, value in message.headers.items():
        mime[name] = value
    if "Message-ID" not in mime:
        mime["Message-ID"] = make_msgid()
    mime.set_content(message.text)
    if message.html is not None:
        mime.add_alternative(message.html, subtype="html")
    return mime


class SmtpEmailSender:
    """Sends over SMTP. Blocking smtplib runs in a thread so the event loop stays free."""

    def __init__(self, settings: EmailProviderSettings, default_sender: str) -> None:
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
        logger.info("email (smtp)", extra={"to": message.to, "subject": message.subject})


def make_email_sender(provider: EmailProviderSettings | None = None) -> EmailSender:
    provider = provider or EmailProviderSettings()
    default_sender = get_settings().email_from
    if provider.email_provider == "smtp":
        return SmtpEmailSender(provider, default_sender)
    return ConsoleEmailSender(default_sender=default_sender)


@lru_cache(maxsize=1)
def get_email_sender() -> EmailSender:
    return make_email_sender()
