"""Sessions: an opaque random token in an HttpOnly cookie, stored hashed.

The cookie holds the token; the ``sessions`` table holds ``sha256(token)``,
so a copy of the table cannot be used to sign in. A session expires after
``session_ttl_hours`` without use, is pushed out again when it is used (at
most once per ``session_renew_after_minutes``), and ends for good
``session_absolute_max_days`` after sign-in.

CSRF uses the double-submit pattern: a second, readable cookie holds a random
value that cookie-authenticated writes must echo in ``X-CSRF-Token``.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Request, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth_config import AuthSettings, get_auth_settings
from app.core.auth_models import Session, User


def now() -> datetime:
    return datetime.now(UTC)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class IssuedSession:
    token: str
    csrf_token: str
    expires_at: datetime
    session_id: uuid.UUID


async def create_session(
    db: AsyncSession, user: User, *, user_agent: str | None, ip_address: str | None
) -> IssuedSession:
    settings = get_auth_settings()
    token = secrets.token_urlsafe(32)
    expires_at = now() + timedelta(hours=settings.session_ttl_hours)
    row = Session(
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=expires_at,
        last_used_at=now(),
        user_agent=(user_agent or "")[:500] or None,
        ip_address=ip_address,
    )
    db.add(row)
    user.last_seen_at = now()
    await db.flush()
    return IssuedSession(
        token=token, csrf_token=secrets.token_urlsafe(24), expires_at=expires_at, session_id=row.id
    )


@dataclass(frozen=True)
class SessionLookup:
    session: Session
    user: User
    renewed: bool


async def lookup_session(db: AsyncSession, token: str) -> SessionLookup | None:
    """The live session for ``token``, renewed when due. None when unknown, expired or revoked."""
    settings = get_auth_settings()
    row = await db.scalar(select(Session).where(Session.token_hash == hash_token(token)))
    current = now()
    if row is None or row.revoked_at is not None or row.expires_at <= current:
        return None
    absolute_end = row.created_at + timedelta(days=settings.session_absolute_max_days)
    if absolute_end <= current:
        return None
    user = await db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    renewed = False
    last_used = row.last_used_at or row.created_at
    if current - last_used >= timedelta(minutes=settings.session_renew_after_minutes):
        row.last_used_at = current
        row.expires_at = min(current + timedelta(hours=settings.session_ttl_hours), absolute_end)
        user.last_seen_at = current
        renewed = True
    return SessionLookup(session=row, user=user, renewed=renewed)


async def revoke_session(db: AsyncSession, token: str) -> None:
    await db.execute(
        update(Session)
        .where(Session.token_hash == hash_token(token), Session.revoked_at.is_(None))
        .values(revoked_at=now())
    )


async def revoke_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> int:
    result = await db.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=now())
    )
    return int(getattr(result, "rowcount", 0) or 0)


# --- cookies --------------------------------------------------------------


def _max_age(expires_at: datetime) -> int:
    return max(0, int((expires_at - now()).total_seconds()))


def set_session_cookies(
    response: Response, token: str, expires_at: datetime, csrf_token: str | None
) -> None:
    settings = get_auth_settings()
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=_max_age(expires_at),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    if csrf_token is not None:
        set_csrf_cookie(response, csrf_token, expires_at, settings)


def set_csrf_cookie(
    response: Response, csrf_token: str, expires_at: datetime, settings: AuthSettings
) -> None:
    response.set_cookie(
        settings.csrf_cookie_name,
        csrf_token,
        max_age=_max_age(expires_at),
        httponly=False,  # the web app reads it and echoes it in a header
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookies(response: Response) -> None:
    settings = get_auth_settings()
    for name in (settings.session_cookie_name, settings.csrf_cookie_name):
        response.delete_cookie(
            name, path="/", secure=settings.cookie_secure, samesite="lax", httponly=False
        )


SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def csrf_ok(request: Request) -> bool:
    """A cookie-authenticated write must echo the CSRF cookie in the CSRF header."""
    if request.method in SAFE_METHODS:
        return True
    settings = get_auth_settings()
    cookie = request.cookies.get(settings.csrf_cookie_name)
    header = request.headers.get(settings.csrf_header_name)
    return bool(cookie and header and hmac.compare_digest(cookie, header))


def client_ip(request: Request) -> str | None:
    """The caller's address. X-Forwarded-For is believed only from a trusted proxy."""
    settings = get_auth_settings()
    peer = request.client.host if request.client else None
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and peer in settings.trusted_proxies:
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        # The right-most address that is not one of our proxies.
        for hop in reversed(hops):
            if hop not in settings.trusted_proxies:
                return hop[:64]
        if hops:
            return hops[0][:64]
    return peer[:64] if peer else None
