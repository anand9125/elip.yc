"""Google sign-in: the OAuth 2.0 authorization code flow with state and PKCE.

1. ``start`` makes a random ``state`` and a PKCE ``code_verifier``, keeps both
   (with where to go afterwards) in a short-lived signed cookie, and sends the
   browser to Google with ``code_challenge = S256(code_verifier)``.
2. ``finish`` checks that the ``state`` Google returns matches the cookie,
   exchanges the ``code`` (with the verifier) for an access token, reads the
   OpenID userinfo, and requires a verified email.

On by config: both ``GOOGLE_CLIENT_ID`` and ``GOOGLE_CLIENT_SECRET``. Tests
replace :data:`transport` with a mocked Google.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.auth_config import get_auth_settings
from app.core.errors import AppError

STATE_COOKIE = "elip_google_state"

# Swapped for an httpx.MockTransport in tests. None means the real network.
transport: httpx.AsyncBaseTransport | None = None


class GoogleSignInError(AppError):
    status_code = 400
    code = "google_sign_in_failed"
    default_message = "Google sign-in did not complete. Try again."


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def code_challenge(verifier: str) -> str:
    return _b64(hashlib.sha256(verifier.encode()).digest())


def _sign(payload: bytes) -> str:
    return _b64(hmac.new(get_auth_settings().secret, payload, hashlib.sha256).digest())


def seal(data: dict[str, Any]) -> str:
    payload = json.dumps(data, separators=(",", ":")).encode()
    return f"{_b64(payload)}.{_sign(payload)}"


def unseal(value: str) -> dict[str, Any] | None:
    try:
        body, signature = value.split(".", 1)
        payload = _unb64(body)
    except ValueError:
        return None
    if not hmac.compare_digest(signature, _sign(payload)):
        return None
    data = json.loads(payload)
    return data if isinstance(data, dict) else None


@dataclass(frozen=True)
class GoogleStart:
    redirect_url: str
    state_cookie: str
    max_age: int


def start(next_path: str) -> GoogleStart:
    settings = get_auth_settings()
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    ttl = settings.google_state_ttl_minutes * 60
    params = {
        "client_id": settings.google_client_id or "",
        "redirect_uri": settings.google_callback_url,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": code_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    cookie = seal(
        {"state": state, "verifier": verifier, "next": next_path, "exp": time.time() + ttl}
    )
    return GoogleStart(
        redirect_url=f"{settings.google_auth_url}?{urlencode(params)}",
        state_cookie=cookie,
        max_age=ttl,
    )


@dataclass(frozen=True)
class GoogleAccount:
    subject: str
    email: str
    name: str | None
    next_path: str


async def finish(code: str, state: str, state_cookie: str | None) -> GoogleAccount:
    settings = get_auth_settings()
    sealed = unseal(state_cookie) if state_cookie else None
    if sealed is None or float(sealed.get("exp", 0)) < time.time():
        raise GoogleSignInError("The sign-in took too long or was started elsewhere. Try again.")
    if not hmac.compare_digest(str(sealed.get("state", "")), state):
        raise GoogleSignInError("The sign-in could not be verified. Try again.")

    async with httpx.AsyncClient(transport=transport, timeout=10.0) as http:
        token_response = await http.post(
            settings.google_token_url,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": settings.google_callback_url,
                "client_id": settings.google_client_id or "",
                "client_secret": (
                    settings.google_client_secret.get_secret_value()
                    if settings.google_client_secret
                    else ""
                ),
                "code_verifier": str(sealed.get("verifier", "")),
            },
            headers={"Accept": "application/json"},
        )
        if token_response.status_code != 200:
            raise GoogleSignInError("Google did not accept the sign-in. Try again.")
        access_token = token_response.json().get("access_token")
        if not access_token:
            raise GoogleSignInError("Google did not accept the sign-in. Try again.")
        info_response = await http.get(
            settings.google_userinfo_url, headers={"Authorization": f"Bearer {access_token}"}
        )
        if info_response.status_code != 200:
            raise GoogleSignInError("Could not read your Google account. Try again.")
        info = info_response.json()

    subject = str(info.get("sub") or "")
    email = str(info.get("email") or "")
    verified = info.get("email_verified") in (True, "true")
    if not subject or not email:
        raise GoogleSignInError("Your Google account did not share an email address.")
    if not verified:
        raise GoogleSignInError("Your Google email address is not verified.")
    name = info.get("name")
    return GoogleAccount(
        subject=subject,
        email=email,
        name=str(name) if name else None,
        next_path=str(sealed.get("next") or "/"),
    )
