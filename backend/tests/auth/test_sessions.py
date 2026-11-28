"""Sessions, cookies, CSRF, sign-out, the current-user dependency and its helpers."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.contracts.enums import UserRole
from app.core.auth import CurrentUser, ensure_owned, ensure_owner, is_owner_or_admin
from app.core.auth_api import safe_next
from app.core.auth_config import AuthSettings
from app.core.auth_models import OtpCode, Session
from app.core.auth_sessions import client_ip, hash_token, set_session_cookies
from app.core.config import get_settings
from app.core.email import ConsoleEmailSender
from app.core.errors import NotFoundError
from tests.auth.conftest import csrf_headers, sign_in

EMAIL = "ravi@example.com"


async def test_signed_out_requests_get_401(client: httpx.AsyncClient) -> None:
    for path in ("/api/me", "/api/auth/session"):
        response = await client.get(path)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthorized"
    response = await client.post("/api/auth/sign-out-everywhere")
    assert response.status_code == 401


async def test_unknown_cookie_is_signed_out(client: httpx.AsyncClient) -> None:
    client.cookies.set("elip_session", "made-up")
    assert (await client.get("/api/me")).status_code == 401


async def test_token_is_stored_hashed(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await sign_in(client, outbox, EMAIL)
    token = client.cookies["elip_session"]
    row = await db.scalar(select(Session))
    assert row is not None
    assert row.token_hash == hash_token(token)
    assert token not in row.token_hash
    assert len(token) >= 40


async def test_session_endpoint(client: httpx.AsyncClient, outbox: ConsoleEmailSender) -> None:
    await sign_in(client, outbox, EMAIL)
    response = await client.get("/api/auth/session")
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["email"] == EMAIL
    expires = datetime.fromisoformat(body["expires_at"])
    assert timedelta(days=29) < expires - datetime.now(UTC) <= timedelta(days=30)


async def test_expired_session_is_refused(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await sign_in(client, outbox, EMAIL)
    await db.execute(update(Session).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await db.commit()
    assert (await client.get("/api/me")).status_code == 401


async def test_absolute_limit_ends_even_an_active_session(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await sign_in(client, outbox, EMAIL)
    await db.execute(update(Session).values(created_at=datetime.now(UTC) - timedelta(days=91)))
    await db.commit()
    assert (await client.get("/api/me")).status_code == 401


async def test_sliding_renewal(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await sign_in(client, outbox, EMAIL)
    soon = datetime.now(UTC) + timedelta(days=2)
    await db.execute(
        update(Session).values(expires_at=soon, last_used_at=datetime.now(UTC) - timedelta(hours=2))
    )
    await db.commit()

    response = await client.get("/api/me")
    assert response.status_code == 200
    renewed_cookie = next(
        c for c in response.headers.get_list("set-cookie") if c.startswith("elip_session=")
    )
    assert "HttpOnly" in renewed_cookie

    await db.commit()
    row = await db.scalar(select(Session))
    assert row is not None
    await db.refresh(row)
    assert row.expires_at > datetime.now(UTC) + timedelta(days=29)

    # A request soon after does not touch the row or the cookie again.
    again = await client.get("/api/me")
    assert not any(c.startswith("elip_session=") for c in again.headers.get_list("set-cookie"))


async def test_sign_out_ends_the_session(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await sign_in(client, outbox, EMAIL)
    token = client.cookies["elip_session"]
    response = await client.post("/api/auth/sign-out", headers=csrf_headers(client))
    assert response.status_code == 200
    assert response.json()["signed_out"] is True
    assert (await client.get("/api/me")).status_code == 401
    # Even a copy of the old cookie no longer works.
    client.cookies.set("elip_session", token)
    assert (await client.get("/api/me")).status_code == 401
    row = await db.scalar(select(Session))
    assert row is not None and row.revoked_at is not None


async def test_sign_out_when_signed_out_is_harmless(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/auth/sign-out")
    assert response.status_code == 200
    assert response.json()["sessions_ended"] == 0


async def test_sign_out_everywhere_ends_every_device(
    db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with (
        httpx.AsyncClient(transport=transport, base_url="http://test") as laptop,
        httpx.AsyncClient(transport=transport, base_url="http://test") as phone,
    ):
        await sign_in(laptop, outbox, EMAIL)
        await db.execute(
            update(OtpCode).values(created_at=OtpCode.created_at - timedelta(seconds=31))
        )
        await db.commit()
        await sign_in(phone, outbox, EMAIL)
        assert (await phone.get("/api/me")).status_code == 200

        response = await laptop.post("/api/auth/sign-out-everywhere", headers=csrf_headers(laptop))
        assert response.status_code == 200
        assert response.json()["sessions_ended"] == 2
        assert (await laptop.get("/api/me")).status_code == 401
        assert (await phone.get("/api/me")).status_code == 401


async def test_cookie_write_without_csrf_header_is_refused(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    await sign_in(client, outbox, EMAIL)
    for headers in ({}, {"X-CSRF-Token": "wrong"}):
        response = await client.post("/api/auth/sign-out-everywhere", headers=headers)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "csrf_failed"
        response = await client.post("/api/auth/sign-out", headers=headers)
        assert response.status_code == 403
    # Reads need no header.
    assert (await client.get("/api/me")).status_code == 200


async def test_dev_header_needs_no_csrf(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/auth/sign-out-everywhere", headers={"X-Dev-User": "dev@example.com"}
    )
    assert response.status_code == 200


async def test_dev_header_is_off_in_production(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "production")
    response = await client.get("/api/me", headers={"X-Dev-User": "dev@example.com"})
    assert response.status_code == 401


async def test_dev_header_keeps_working_in_tests(client: httpx.AsyncClient) -> None:
    response = await client.get(
        "/api/me", headers={"X-Dev-User": "boss@example.com", "X-Dev-Role": "admin"}
    )
    assert response.status_code == 200
    assert response.json()["role"] == "admin"


def test_cookies_are_secure_outside_development(
    auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "production")
    monkeypatch.setattr(auth_settings, "auth_secret", None)
    response = Response()
    set_session_cookies(response, "tok", datetime.now(UTC) + timedelta(days=1), "csrf")
    cookies = response.headers.getlist("set-cookie")
    assert all("Secure" in c for c in cookies)
    assert any("HttpOnly" in c and c.startswith("elip_session=") for c in cookies)
    with pytest.raises(RuntimeError, match="AUTH_SECRET"):
        _ = auth_settings.secret


def _request(peer: str, forwarded: str | None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234)})


def test_client_ip_trusts_forwarded_only_from_a_proxy() -> None:
    assert client_ip(_request("127.0.0.1", "203.0.113.5")) == "203.0.113.5"
    assert client_ip(_request("127.0.0.1", "1.1.1.1, 203.0.113.5")) == "203.0.113.5"
    assert client_ip(_request("198.51.100.1", "203.0.113.5")) == "198.51.100.1"
    assert client_ip(_request("127.0.0.1", None)) == "127.0.0.1"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/matches", "/matches"),
        ("/settings?tab=1", "/settings?tab=1"),
        (None, "/"),
        ("", "/"),
        ("https://evil.test/", "/"),
        ("//evil.test", "/"),
        ("/\\evil.test", "/"),
        ("matches", "/"),
    ],
)
def test_safe_next(value: str | None, expected: str) -> None:
    assert safe_next(value) == expected


def _user(role: UserRole = UserRole.CANDIDATE) -> CurrentUser:
    return CurrentUser(id=uuid.uuid4(), email="x@example.com", role=role)


def test_ownership_helpers() -> None:
    user = _user()
    admin = _user(UserRole.ADMIN)
    other = uuid.uuid4()
    assert is_owner_or_admin(user, user.id)
    assert not is_owner_or_admin(user, other)
    assert not is_owner_or_admin(user, None)
    assert is_owner_or_admin(admin, other)
    ensure_owner(user, user.id)
    with pytest.raises(NotFoundError):
        ensure_owner(user, other)

    class Row:
        def __init__(self, user_id: uuid.UUID) -> None:
            self.user_id = user_id

    mine = Row(user.id)
    assert ensure_owned(user, mine) is mine
    with pytest.raises(NotFoundError):
        ensure_owned(user, Row(other))
    with pytest.raises(NotFoundError):
        ensure_owned(user, None)


async def test_require_role(db: AsyncSession) -> None:
    from fastapi import Depends, FastAPI

    from app.core.auth import require_role
    from app.core.errors import install_error_handlers

    app = FastAPI()
    install_error_handlers(app)

    @app.get("/company-only")
    async def company_only(
        user: CurrentUser = Depends(require_role(UserRole.COMPANY_MEMBER)),
    ) -> dict[str, str]:
        return {"role": user.role.value}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        assert (await http.get("/company-only")).status_code == 401
        candidate = await http.get("/company-only", headers={"X-Dev-User": "c@example.com"})
        assert candidate.status_code == 403
        member = await http.get(
            "/company-only",
            headers={"X-Dev-User": "m@example.com", "X-Dev-Role": "company_member"},
        )
        assert member.status_code == 200
        admin = await http.get(
            "/company-only", headers={"X-Dev-User": "a@example.com", "X-Dev-Role": "admin"}
        )
        assert admin.status_code == 200
