"""HTTP routes for sign-in and sessions. Mounted at ``/api/auth`` by ``app.main``."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import AuthProvider
from app.core import auth_codes, auth_google, ratelimit
from app.core.auth import CurrentUser, get_current_user
from app.core.auth_config import get_auth_settings
from app.core.auth_models import User
from app.core.auth_sessions import (
    clear_session_cookies,
    client_ip,
    create_session,
    csrf_ok,
    lookup_session,
    now,
    revoke_all_sessions,
    revoke_session,
    set_session_cookies,
)
from app.core.db import get_session
from app.core.errors import ErrorResponse, ForbiddenError, NotFoundError, UnauthorizedError

router = APIRouter(prefix="/auth", tags=["auth"])

DbSession = Annotated[AsyncSession, Depends(get_session, scope="function")]


class RequestCodeBody(BaseModel):
    email: EmailStr


class RequestCodeResponse(BaseModel):
    """The same answer whether or not the email has an account."""

    sent: bool = True
    expires_in_seconds: int
    resend_after_seconds: int


class VerifyCodeBody(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\s*\d{6}\s*$", description="The six digits from the email.")


class SessionResponse(BaseModel):
    user: CurrentUser
    expires_at: datetime


class ProvidersResponse(BaseModel):
    email: bool = True
    google: bool


class SignedOutResponse(BaseModel):
    signed_out: bool = True
    sessions_ended: int = 1


def safe_next(value: str | None) -> str:
    """Only same-site relative paths; anything else becomes ``/``.

    Browsers drop tabs and newlines from a URL and read a backslash as a
    slash, so ``/\t/evil.test`` and ``/\\evil.test`` would leave the site (L3):
    any control character, space or backslash is refused, as is ``//``.
    """
    if (
        not value
        or len(value) > 2000
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in value)
    ):
        return "/"
    return value


def _require_csrf(request: Request) -> None:
    if not csrf_ok(request):
        raise ForbiddenError(
            "This request is missing its security token. Reload the page and try again.",
            code="csrf_failed",
        )


@router.get("/providers", response_model=ProvidersResponse)
async def providers() -> ProvidersResponse:
    """Which sign-in methods are switched on."""
    return ProvidersResponse(google=get_auth_settings().google_enabled)


@router.post(
    "/email/request",
    response_model=RequestCodeResponse,
    status_code=202,
    responses={429: {"model": ErrorResponse}},
)
async def request_code(
    body: RequestCodeBody, request: Request, db: DbSession
) -> RequestCodeResponse:
    """Email a six-digit sign-in code. Never says whether the email has an account."""
    sent = await auth_codes.request_code(db, str(body.email), ip_address=client_ip(request))
    return RequestCodeResponse(
        expires_in_seconds=sent.expires_in_seconds,
        resend_after_seconds=sent.resend_after_seconds,
    )


async def _start_session(
    db: AsyncSession, user: User, request: Request, response: Response
) -> SessionResponse:
    if not user.is_active:
        raise UnauthorizedError("This account is disabled.")
    # A browser that signs in again never keeps the session it came with (L3).
    old = request.cookies.get(get_auth_settings().session_cookie_name)
    if old:
        await revoke_session(db, old)
    issued = await create_session(
        db, user, user_agent=request.headers.get("user-agent"), ip_address=client_ip(request)
    )
    set_session_cookies(response, issued.token, issued.expires_at, issued.csrf_token)
    return SessionResponse(user=CurrentUser.model_validate(user), expires_at=issued.expires_at)


@router.post(
    "/email/verify",
    response_model=SessionResponse,
    responses={400: {"model": ErrorResponse}},
)
async def verify_code(
    body: VerifyCodeBody, request: Request, response: Response, db: DbSession
) -> SessionResponse:
    """Check the code; on success start a session (cookies) and return the user.

    429 after too many wrong codes from one address, across all emails."""
    ip = client_ip(request)
    ratelimit.wrong_codes_per_ip.check(ip)
    try:
        user = await auth_codes.verify_code(db, str(body.email), body.code)
    except auth_codes.CodeRejectedError:
        ratelimit.wrong_codes_per_ip.record(ip)
        raise
    return await _start_session(db, user, request, response)


@router.get("/session", response_model=SessionResponse)
async def current_session(
    request: Request, db: DbSession, user: Annotated[CurrentUser, Depends(get_current_user)]
) -> SessionResponse:
    """The signed-in user and when the session ends."""
    token = request.cookies.get(get_auth_settings().session_cookie_name)
    found = await lookup_session(db, token) if token else None
    if found is None:
        # Signed in through the development header: there is no session row.
        return SessionResponse(user=user, expires_at=now())
    return SessionResponse(user=user, expires_at=found.session.expires_at)


@router.post("/sign-out", response_model=SignedOutResponse)
async def sign_out(request: Request, response: Response, db: DbSession) -> SignedOutResponse:
    """End this session. Safe to call when already signed out."""
    token = request.cookies.get(get_auth_settings().session_cookie_name)
    if token:
        _require_csrf(request)
        await revoke_session(db, token)
    clear_session_cookies(response)
    return SignedOutResponse(sessions_ended=1 if token else 0)


@router.post("/sign-out-everywhere", response_model=SignedOutResponse)
async def sign_out_everywhere(
    response: Response, db: DbSession, user: Annotated[CurrentUser, Depends(get_current_user)]
) -> SignedOutResponse:
    """End every session of the signed-in user, on every device."""
    ended = await revoke_all_sessions(db, user.id)
    clear_session_cookies(response)
    return SignedOutResponse(sessions_ended=ended)


def _google_or_404() -> None:
    if not get_auth_settings().google_enabled:
        raise NotFoundError("Google sign-in is not switched on.")


@router.get("/google/start", response_class=RedirectResponse, status_code=302)
async def google_start(next: str | None = None) -> RedirectResponse:
    """Send the browser to Google. 404 when Google sign-in is not configured."""
    _google_or_404()
    started = auth_google.start(safe_next(next))
    redirect = RedirectResponse(started.redirect_url, status_code=302)
    settings = get_auth_settings()
    redirect.set_cookie(
        auth_google.STATE_COOKIE,
        started.state_cookie,
        max_age=started.max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/auth/google",
    )
    return redirect


@router.get("/google/callback", response_class=RedirectResponse, status_code=302)
async def google_callback(
    request: Request,
    db: DbSession,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Google sends the browser back here. Starts a session and goes to ``next``."""
    _google_or_404()
    settings = get_auth_settings()
    web = settings.web_origin

    def fail(reason: str) -> RedirectResponse:
        redirect = RedirectResponse(
            f"{web}/sign-in?{urlencode({'error': reason})}", status_code=302
        )
        redirect.delete_cookie(auth_google.STATE_COOKIE, path="/api/auth/google")
        return redirect

    if error or not code or not state:
        return fail("google_cancelled")
    try:
        account = await auth_google.finish(
            code, state, request.cookies.get(auth_google.STATE_COOKIE)
        )
    except auth_google.GoogleSignInError:
        return fail("google_failed")
    user = await auth_codes.find_or_create_user(
        db, account.email, provider=AuthProvider.GOOGLE, subject=account.subject, name=account.name
    )
    if not user.is_active:
        return fail("account_disabled")
    redirect = RedirectResponse(f"{web}{safe_next(account.next_path)}", status_code=302)
    old = request.cookies.get(settings.session_cookie_name)
    if old:
        await revoke_session(db, old)
    issued = await create_session(
        db, user, user_agent=request.headers.get("user-agent"), ip_address=client_ip(request)
    )
    set_session_cookies(redirect, issued.token, issued.expires_at, issued.csrf_token)
    redirect.delete_cookie(auth_google.STATE_COOKIE, path="/api/auth/google")
    return redirect
