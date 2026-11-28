"""Email one-time codes: every rule in the P1-S5 brief."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_config import AuthSettings
from app.core.auth_models import AuthIdentity, OtpCode, User
from app.core.email import ConsoleEmailSender
from tests.auth.conftest import last_code, sign_in

EMAIL = "asha@example.com"


async def _request(
    client: httpx.AsyncClient, email: str = EMAIL, ip: str | None = None
) -> httpx.Response:
    headers = {"X-Forwarded-For": ip} if ip else {}
    return await client.post("/api/auth/email/request", json={"email": email}, headers=headers)


async def _verify(client: httpx.AsyncClient, code: str, email: str = EMAIL) -> httpx.Response:
    return await client.post("/api/auth/email/verify", json={"email": email, "code": code})


async def _allow_resend(db: AsyncSession) -> None:
    """Move every code back in time so the resend wait has passed."""
    await db.execute(update(OtpCode).values(created_at=OtpCode.created_at - timedelta(seconds=31)))
    await db.commit()


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


async def test_request_sends_a_six_digit_code(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    response = await _request(client, "Asha@Example.com")
    assert response.status_code == 202
    assert response.json() == {"sent": True, "expires_in_seconds": 600, "resend_after_seconds": 30}
    code = last_code(outbox, EMAIL)
    assert len(code) == 6 and code.isdigit()
    assert outbox.sent[-1].to == EMAIL
    assert code in outbox.sent[-1].subject


async def test_code_is_hashed_at_rest(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await _request(client)
    code = last_code(outbox, EMAIL)
    row = await db.scalar(select(OtpCode))
    assert row is not None
    assert code not in row.code_hash
    assert len(row.code_hash) == 64
    assert row.expires_at - row.created_at == pytest.approx(
        timedelta(minutes=10), abs=timedelta(seconds=5)
    )


async def test_response_does_not_reveal_whether_an_account_exists(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    db.add(User(email="known@example.com", role="candidate"))
    await db.commit()
    known = await _request(client, "known@example.com")
    unknown = await _request(client, "nobody@example.com")
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert {m.to for m in outbox.sent} == {"known@example.com", "nobody@example.com"}
    # Asking for a code creates no user.
    assert await db.scalar(select(func.count()).select_from(User)) == 1


async def test_first_sign_in_creates_the_user_and_sets_cookies(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    response = await sign_in(client, outbox, EMAIL)
    body = response.json()
    assert body["user"]["email"] == EMAIL
    assert body["user"]["role"] == "candidate"

    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("elip_session="))
    csrf_cookie = next(c for c in cookies if c.startswith("elip_csrf="))
    assert "HttpOnly" in session_cookie
    assert "samesite=lax" in session_cookie.lower()
    assert "Secure" not in session_cookie  # development and tests run on plain http
    assert "HttpOnly" not in csrf_cookie

    user = await db.scalar(select(User).where(User.email == EMAIL))
    assert user is not None
    identity = await db.scalar(select(AuthIdentity).where(AuthIdentity.user_id == user.id))
    assert identity is not None and identity.provider == "email_otp" and identity.subject == EMAIL

    me = await client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["email"] == EMAIL


async def test_second_sign_in_reuses_the_user(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    first = await sign_in(client, outbox, EMAIL)
    await _allow_resend(db)
    second = await sign_in(client, outbox, EMAIL)
    assert first.json()["user"]["id"] == second.json()["user"]["id"]
    assert await db.scalar(select(func.count()).select_from(AuthIdentity)) == 1


async def test_expired_code_is_refused(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await _request(client)
    code = last_code(outbox, EMAIL)
    await db.execute(update(OtpCode).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await db.commit()
    response = await _verify(client, code)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "code_expired"
    assert (await client.get("/api/me")).status_code == 401


async def test_reused_code_is_refused(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    await _request(client)
    code = last_code(outbox, EMAIL)
    assert (await _verify(client, code)).status_code == 200
    client.cookies.clear()
    again = await _verify(client, code)
    assert again.status_code == 400
    assert again.json()["error"]["code"] == "code_used"


async def test_sixth_attempt_is_refused_even_with_the_right_code(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await _request(client)
    code = last_code(outbox, EMAIL)
    for attempt in range(1, 6):
        response = await _verify(client, _wrong(code))
        assert response.status_code == 400
        error = response.json()["error"]
        if attempt < 5:
            assert error["code"] == "invalid_code"
            assert error["details"]["attempts_left"] == 5 - attempt
        else:
            assert error["code"] == "code_locked"
    sixth = await _verify(client, code)
    assert sixth.status_code == 400
    assert sixth.json()["error"]["code"] == "code_locked"
    row = await db.scalar(select(OtpCode))
    assert row is not None and row.attempts == 5 and row.consumed_at is None
    assert await db.scalar(select(func.count()).select_from(User)) == 0


async def test_right_code_after_some_wrong_tries_still_works(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    await _request(client)
    code = last_code(outbox, EMAIL)
    for _ in range(4):
        assert (await _verify(client, _wrong(code))).status_code == 400
    assert (await _verify(client, code)).status_code == 200


async def test_a_new_code_replaces_the_old_one(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await _request(client)
    old = last_code(outbox, EMAIL)
    await _allow_resend(db)
    await _request(client)
    new = last_code(outbox, EMAIL)
    if old != new:
        refused = await _verify(client, old)
        assert refused.status_code == 400
    assert (await _verify(client, new)).status_code == 200


async def test_no_code_for_this_email(client: httpx.AsyncClient) -> None:
    response = await _verify(client, "123456", "never@example.com")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "no_code"


@pytest.mark.parametrize("code", ["12345", "1234567", "abcdef", ""])
async def test_malformed_code_is_a_validation_error(client: httpx.AsyncClient, code: str) -> None:
    response = await _verify(client, code)
    assert response.status_code == 422


async def test_malformed_email_is_a_validation_error(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/auth/email/request", json={"email": "not-an-email"})
    assert response.status_code == 422


async def test_resend_too_soon_is_rate_limited(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    assert (await _request(client)).status_code == 202
    second = await _request(client)
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limited"
    assert 0 < second.json()["error"]["details"]["retry_after_seconds"] <= 30
    assert len(outbox.sent) == 1


async def test_per_email_hourly_limit(
    client: httpx.AsyncClient, db: AsyncSession, auth_settings: AuthSettings
) -> None:
    for _ in range(auth_settings.otp_max_per_email_per_hour):
        assert (await _request(client)).status_code == 202
        await _allow_resend(db)
    blocked = await _request(client)
    assert blocked.status_code == 429
    assert "this email" in blocked.json()["error"]["message"]
    # Another email from the same place is still fine.
    assert (await _request(client, "other@example.com")).status_code == 202


async def test_per_ip_hourly_limit(
    client: httpx.AsyncClient, auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth_settings, "otp_max_per_ip_per_hour", 3)
    for i in range(3):
        assert (await _request(client, f"p{i}@example.com", ip="203.0.113.9")).status_code == 202
    blocked = await _request(client, "p9@example.com", ip="203.0.113.9")
    assert blocked.status_code == 429
    assert "network" in blocked.json()["error"]["message"]
    # A different address is not affected.
    assert (await _request(client, "p9@example.com", ip="198.51.100.7")).status_code == 202


async def test_a_failed_attempt_is_counted_even_though_the_request_fails(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    await _request(client)
    code = last_code(outbox, EMAIL)
    await _verify(client, _wrong(code))
    await db.commit()  # end any snapshot so the next read sees the other transaction
    row = await db.scalar(select(OtpCode))
    assert row is not None and row.attempts == 1


async def test_disabled_user_cannot_sign_in(
    client: httpx.AsyncClient, db: AsyncSession, outbox: ConsoleEmailSender
) -> None:
    db.add(User(email=EMAIL, role="candidate", is_active=False))
    await db.commit()
    await _request(client)
    response = await _verify(client, last_code(outbox, EMAIL))
    assert response.status_code == 401
