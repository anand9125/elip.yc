"""Sessions and sign-in (L3 area 3), and enumeration on the sign-in routes (area 8)."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.auth import dev_auth_allowed
from app.core.auth_api import safe_next
from app.core.auth_models import Session
from app.core.auth_sessions import hash_token
from app.core.config import get_settings
from app.core.email import ConsoleEmailSender
from tests.auth.conftest import last_code, sign_in
from tests.security.test_access import RULES, _request_args
from tests.security.world import build_world


@pytest.fixture(autouse=True)
def _fresh_limits() -> Iterator[None]:
    ratelimit.reset_all()
    yield
    ratelimit.reset_all()


@pytest.fixture
def outbox() -> Iterator[ConsoleEmailSender]:
    from app.core.email import get_email_sender

    sender = get_email_sender()
    assert isinstance(sender, ConsoleEmailSender)
    sender.sent.clear()
    yield sender
    sender.sent.clear()


WRITES = sorted(
    op
    for op, rule in RULES.items()
    if rule.kind != "public" and op.split(" ", 1)[0] in ("POST", "PUT", "PATCH", "DELETE")
)


async def test_every_cookie_write_needs_the_csrf_header(
    db: AsyncSession, client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    """Every write behind sign-in, streaming and upload routes included, refuses a
    cookie-authenticated request without the CSRF header (and with a wrong one)."""
    w = await build_world(db, client)
    await sign_in(client, outbox, "csrf@example.com")
    assert client.cookies.get("elip_session")
    refused: list[str] = []
    for op in WRITES:
        method, path, kwargs = _request_args(op, RULES[op], w)
        for headers in ({}, {"X-CSRF-Token": "forged"}):
            r = await client.request(method, path, headers=headers, **kwargs)
            if r.status_code != 403 or r.json()["error"]["code"] != "csrf_failed":
                refused.append(f"{op} {headers}: {r.status_code}")
    assert len(WRITES) > 50
    assert not refused, refused


async def test_signing_in_again_ends_the_old_session(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender, db: AsyncSession
) -> None:
    """Session fixation: a cookie planted before sign-in never survives it."""
    await sign_in(client, outbox, "fixed@example.com")
    planted = client.cookies["elip_session"]
    ratelimit.reset_all()
    # The same browser signs in (as someone else, or again).
    await client.post("/api/auth/email/request", json={"email": "victim@example.com"})
    code = last_code(outbox, "victim@example.com")
    r = await client.post(
        "/api/auth/email/verify", json={"email": "victim@example.com", "code": code}
    )
    assert r.status_code == 200
    assert client.cookies["elip_session"] != planted
    row = await db.scalar(select(Session).where(Session.token_hash == hash_token(planted)))
    assert row is not None and row.revoked_at is not None
    stale = httpx.Cookies({"elip_session": planted})
    r = await client.get("/api/me", cookies=stale)
    assert r.status_code == 401


async def test_cookie_flags(client: httpx.AsyncClient, outbox: ConsoleEmailSender) -> None:
    r = await sign_in(client, outbox, "flags@example.com")
    cookies = {c.split("=", 1)[0]: c.lower() for c in r.headers.get_list("set-cookie")}
    assert "httponly" in cookies["elip_session"] and "samesite=lax" in cookies["elip_session"]
    assert "path=/" in cookies["elip_session"]
    assert "httponly" not in cookies["elip_csrf"]  # the web app echoes it


async def test_code_guessing_is_limited_per_address_across_emails(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    """One wrong guess at each of many accounts: the address is stopped."""
    limit = ratelimit.wrong_codes_per_ip.limit
    for n in range(limit):
        email = f"spray{n}@example.com"
        r = await client.post("/api/auth/email/verify", json={"email": email, "code": "123456"})
        assert r.status_code == 400
    r = await client.post(
        "/api/auth/email/verify", json={"email": "x@example.com", "code": "1" * 6}
    )
    assert r.status_code == 429
    # Even the right code is refused from that address until the window passes.
    await client.post("/api/auth/email/request", json={"email": "real@example.com"})
    code = last_code(outbox, "real@example.com")
    r = await client.post(
        "/api/auth/email/verify", json={"email": "real@example.com", "code": code}
    )
    assert r.status_code == 429


async def test_code_is_locked_after_five_wrong_tries_and_cannot_be_replayed(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender
) -> None:
    await client.post("/api/auth/email/request", json={"email": "lock@example.com"})
    code = last_code(outbox, "lock@example.com")
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(5):
        await client.post(
            "/api/auth/email/verify", json={"email": "lock@example.com", "code": wrong}
        )
    r = await client.post(
        "/api/auth/email/verify", json={"email": "lock@example.com", "code": code}
    )
    assert r.json()["error"]["code"] == "code_locked"

    ratelimit.reset_all()
    client.cookies.clear()
    await sign_in(client, outbox, "replay@example.com")
    code = last_code(outbox, "replay@example.com")
    r = await client.post(
        "/api/auth/email/verify", json={"email": "replay@example.com", "code": code}
    )
    assert r.json()["error"]["code"] == "code_used"


async def test_sign_out_everywhere_ends_every_session(
    client: httpx.AsyncClient, outbox: ConsoleEmailSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.auth_config import get_auth_settings

    monkeypatch.setattr(get_auth_settings(), "otp_resend_after_seconds", 0)
    await sign_in(client, outbox, "many@example.com")
    first = client.cookies["elip_session"]
    other = httpx.AsyncClient(transport=client._transport, base_url="http://test")
    ratelimit.reset_all()
    async with other:
        await other.post("/api/auth/email/request", json={"email": "many@example.com"})
        code = last_code(outbox, "many@example.com")
        await other.post("/api/auth/email/verify", json={"email": "many@example.com", "code": code})
        second = other.cookies["elip_session"]
        r = await other.post(
            "/api/auth/sign-out-everywhere", headers={"X-CSRF-Token": other.cookies["elip_csrf"]}
        )
        assert r.status_code == 200 and r.json()["sessions_ended"] == 2
    for token in (first, second):
        r = await client.get("/api/me", cookies=httpx.Cookies({"elip_session": token}))
        assert r.status_code == 401


async def test_request_code_does_not_reveal_whether_an_account_exists(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    from app.core.auth_models import User

    db.add(User(email="known@example.com", name="Known"))
    await db.commit()
    known = await client.post("/api/auth/email/request", json={"email": "known@example.com"})
    unknown = await client.post("/api/auth/email/request", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    # A wrong code is answered the same for a known and an unknown email.
    a = await client.post(
        "/api/auth/email/verify", json={"email": "known@example.com", "code": "1" * 6}
    )
    b = await client.post(
        "/api/auth/email/verify", json={"email": "nobody@example.com", "code": "1" * 6}
    )
    assert a.status_code == b.status_code == 400


@pytest.mark.parametrize(
    "value",
    [
        "//evil.test",
        "/\\evil.test",
        "/\t/evil.test",
        "/\n/evil.test",
        "/\r\n/evil.test",
        " /evil",
        "/ /evil.test",
        "https://evil.test",
        "javascript:alert(1)",
        "/\x00/evil.test",
        "/" + "a" * 3000,
    ],
)
def test_next_never_leaves_the_site(value: str) -> None:
    assert safe_next(value) == "/"


@pytest.mark.parametrize("value", ["/", "/matches", "/company/roles?tab=1#x", "/a/b%2Fc"])
def test_next_keeps_same_site_paths(value: str) -> None:
    assert safe_next(value) == value


async def test_development_header_is_off_outside_development(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    headers = {"X-Dev-User": "boss@example.com", "X-Dev-Role": "admin"}
    for env in ("production",):
        monkeypatch.setattr(settings, "app_env", env)
        assert (await client.get("/api/me", headers=headers)).status_code == 401
    monkeypatch.setattr(settings, "app_env", "test")
    monkeypatch.setattr(settings, "dev_auth_enabled", False)
    assert (await client.get("/api/me", headers=headers)).status_code == 401


async def test_development_header_only_from_this_machine(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the default APP_ENV=development, a request from another machine cannot use it."""
    from app.main import app

    monkeypatch.setattr(get_settings(), "app_env", "development")
    headers = {"X-Dev-User": "boss@example.com", "X-Dev-Role": "admin"}
    remote = httpx.ASGITransport(app=app, client=("203.0.113.9", 4000))
    async with httpx.AsyncClient(transport=remote, base_url="http://test") as http:
        assert (await http.get("/api/me", headers=headers)).status_code == 401
    local = httpx.ASGITransport(app=app, client=("127.0.0.1", 4000))
    async with httpx.AsyncClient(transport=local, base_url="http://test") as http:
        assert (await http.get("/api/me", headers=headers)).status_code == 200
    assert dev_auth_allowed() is True  # no request: background code paths keep working
