"""Email behind one interface. The console sender logs the message instead of sending it."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str | None = None
    sender: str | None = None
    tags: dict[str, str] = field(default_factory=dict)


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


@lru_cache(maxsize=1)
def get_email_sender() -> EmailSender:
    settings = get_settings()
    return ConsoleEmailSender(default_sender=settings.email_from)
