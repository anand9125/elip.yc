"""Google sign-in against a mocked Google: state, PKCE, account linking, switched off by config."""

from __future__ import annotations

import base64
import hashlib
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import auth_google
from app.core.auth_config import AuthSettings
from app.core.auth_models import AuthIdentity, User


class FakeGoogle:
    """Answers the token and userinfo endpoints and checks what the app sends."""

    def __init__(self) -> None:
        self.challenges: dict[str, str] = {}  # auth code -> code_challenge
        self.userinfo: dict[str, Any] = {
            "sub": "google-123",
            "email": "Mina@Example.com",
            "email_verified": True,
            "name": "Mina Park",
        }
        self.token_requests: list[dict[str, list[str]]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            form = parse_qs(request.content.decode())
            self.token_requests.append(form)
            code = form["code"][0]
            verifier = form["code_verifier"][0]
            expected = self.challenges.get(code)
            digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            if expected is None or digest.rstrip(b"=").decode() != expected:
                return httpx.Response(400, json={"error": "invalid_grant"})
            if form["client_secret"] != ["shh"] or form["grant_type"] != ["authorization_code"]:
                return httpx.Response(401, json={"error": "invalid_client"})
            return httpx.Response(200, json={"access_token": "at-1", "token_type": "Bearer"})
        if request.url.path == "/userinfo":
            if request.headers.get("authorization") != "Bearer at-1":
                return httpx.Response(401)
            return httpx.Response(200, json=self.userinfo)
        return httpx.Response(404)


@pytest.fixture
def google(auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch) -> FakeGoogle:
    fake = FakeGoogle()
    monkeypatch.setattr(auth_settings, "google_client_id", "client-1")
    monkeypatch.setattr(auth_settings, "google_client_secret", SecretStr("shh"))
    monkeypatch.setattr(auth_settings, "google_auth_url", "https://google.test/auth")
    monkeypatch.setattr(auth_settings, "google_token_url", "https://google.test/token")
    monkeypatch.setattr(auth_settings, "google_userinfo_url", "https://google.test/userinfo")
    monkeypatch.setattr(auth_settings, "web_url", "http://web.test")
    monkeypatch.setattr(auth_google, "transport", httpx.MockTransport(fake.handler))
    return fake


async def _start(
    client: httpx.AsyncClient, google: FakeGoogle, next_path: str = "/matches"
) -> dict[str, str]:
    response = await client.get("/api/auth/google/start", params={"next": next_path})
    assert response.status_code == 302
    location = urlparse(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == "https://google.test/auth"
    params = {k: v[0] for k, v in parse_qs(location.query).items()}
    google.challenges["auth-code-1"] = params["code_challenge"]
    return params


async def test_switched_off_without_credentials(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/auth/providers")).json() == {"email": True, "google": False}
    assert (await client.get("/api/auth/google/start")).status_code == 404
    assert (await client.get("/api/auth/google/callback?code=x&state=y")).status_code == 404


async def test_providers_shows_google_when_configured(
    client: httpx.AsyncClient, google: FakeGoogle
) -> None:
    assert (await client.get("/api/auth/providers")).json()["google"] is True


async def test_start_sends_state_and_pkce(client: httpx.AsyncClient, google: FakeGoogle) -> None:
    params = await _start(client, google)
    assert params["client_id"] == "client-1"
    assert params["response_type"] == "code"
    assert params["code_challenge_method"] == "S256"
    assert len(params["state"]) >= 20
    assert len(params["code_challenge"]) == 43
    assert params["redirect_uri"] == "http://web.test/api/auth/google/callback"
    assert "openid" in params["scope"] and "email" in params["scope"]
    assert auth_google.STATE_COOKIE in client.cookies


async def test_full_flow_creates_user_and_session(
    client: httpx.AsyncClient, db: AsyncSession, google: FakeGoogle
) -> None:
    params = await _start(client, google, "/resume")
    response = await client.get(
        "/api/auth/google/callback", params={"code": "auth-code-1", "state": params["state"]}
    )
    assert response.status_code == 302
    assert response.headers["location"] == "http://web.test/resume"
    assert "elip_session" in client.cookies

    me = await client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["email"] == "mina@example.com"
    assert me.json()["name"] == "Mina Park"
    identity = await db.scalar(select(AuthIdentity).where(AuthIdentity.provider == "google"))
    assert identity is not None and identity.subject == "google-123"
    # The verifier sent to Google is the one behind the challenge (FakeGoogle checks it).
    assert google.token_requests[0]["redirect_uri"] == ["http://web.test/api/auth/google/callback"]


async def test_links_to_an_existing_email_user(
    client: httpx.AsyncClient, db: AsyncSession, google: FakeGoogle
) -> None:
    db.add(User(email="mina@example.com", role="candidate"))
    await db.commit()
    params = await _start(client, google)
    await client.get(
        "/api/auth/google/callback", params={"code": "auth-code-1", "state": params["state"]}
    )
    assert await db.scalar(select(func.count()).select_from(User)) == 1
    assert (await client.get("/api/me")).status_code == 200


async def test_wrong_state_is_refused(client: httpx.AsyncClient, google: FakeGoogle) -> None:
    await _start(client, google)
    response = await client.get(
        "/api/auth/google/callback", params={"code": "auth-code-1", "state": "forged"}
    )
    assert response.status_code == 302
    assert response.headers["location"] == "http://web.test/sign-in?error=google_failed"
    assert "elip_session" not in client.cookies


async def test_missing_state_cookie_is_refused(
    client: httpx.AsyncClient, google: FakeGoogle
) -> None:
    params = await _start(client, google)
    client.cookies.clear()
    response = await client.get(
        "/api/auth/google/callback", params={"code": "auth-code-1", "state": params["state"]}
    )
    assert response.headers["location"].endswith("error=google_failed")


async def test_tampered_state_cookie_is_refused() -> None:
    sealed = auth_google.seal({"state": "s", "verifier": "v", "next": "/", "exp": 9e12})
    body, sig = sealed.split(".")
    assert auth_google.unseal(sealed) is not None
    assert auth_google.unseal(body + "." + sig[:-2] + "AA") is None
    assert auth_google.unseal("garbage") is None


async def test_wrong_verifier_is_refused_by_google(
    client: httpx.AsyncClient, google: FakeGoogle
) -> None:
    params = await _start(client, google)
    google.challenges["auth-code-1"] = "not-the-challenge"
    response = await client.get(
        "/api/auth/google/callback", params={"code": "auth-code-1", "state": params["state"]}
    )
    assert response.headers["location"].endswith("error=google_failed")


async def test_unverified_email_is_refused(client: httpx.AsyncClient, google: FakeGoogle) -> None:
    google.userinfo["email_verified"] = False
    params = await _start(client, google)
    response = await client.get(
        "/api/auth/google/callback", params={"code": "auth-code-1", "state": params["state"]}
    )
    assert response.headers["location"].endswith("error=google_failed")
    assert (await client.get("/api/me")).status_code == 401


async def test_cancelled_at_google(client: httpx.AsyncClient, google: FakeGoogle) -> None:
    await _start(client, google)
    response = await client.get("/api/auth/google/callback", params={"error": "access_denied"})
    assert response.headers["location"].endswith("error=google_cancelled")


async def test_unsafe_next_falls_back_to_home(
    client: httpx.AsyncClient, google: FakeGoogle
) -> None:
    params = await _start(client, google, "https://evil.test/")
    response = await client.get(
        "/api/auth/google/callback", params={"code": "auth-code-1", "state": params["state"]}
    )
    assert response.headers["location"] == "http://web.test/"
