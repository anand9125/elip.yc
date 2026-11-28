"""Helpers for the auth tests: read codes from the console sender, sign in."""

from __future__ import annotations

import re
from collections.abc import Iterator

import httpx
import pytest

from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.email import ConsoleEmailSender, get_email_sender


@pytest.fixture
def outbox() -> Iterator[ConsoleEmailSender]:
    sender = get_email_sender()
    assert isinstance(sender, ConsoleEmailSender)
    sender.sent.clear()
    yield sender
    sender.sent.clear()


@pytest.fixture
def auth_settings() -> AuthSettings:
    """The live auth settings; changes made through monkeypatch are undone after the test."""
    return get_auth_settings()


def last_code(outbox: ConsoleEmailSender, email: str) -> str:
    for message in reversed(outbox.sent):
        if message.to == email.lower():
            match = re.search(r"\b(\d{6})\b", message.text)
            assert match, message.text
            return match.group(1)
    raise AssertionError(f"no email to {email}")


async def sign_in(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender, email: str
) -> httpx.Response:
    response = await client.post("/api/auth/email/request", json={"email": email})
    assert response.status_code == 202, response.text
    code = last_code(outbox, email)
    response = await client.post("/api/auth/email/verify", json={"email": email, "code": code})
    assert response.status_code == 200, response.text
    return response


def csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["elip_csrf"]}
