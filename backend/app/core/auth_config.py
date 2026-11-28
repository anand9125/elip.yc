"""Settings for sign-in and sessions.

Kept apart from :mod:`app.core.config` so the auth step owns them. They load
from the same files and environment (``.env``, ``.env.session``, real env).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import ENV_FILES, get_settings

# Only for development and tests. Production refuses to start without AUTH_SECRET.
_DEV_SECRET = "elip-yc-development-auth-secret-not-for-production"


class AuthSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILES, env_file_encoding="utf-8", extra="ignore", env_prefix=""
    )

    # Peppers code hashes and signs the Google sign-in state cookie.
    auth_secret: SecretStr | None = None

    # --- sessions ---------------------------------------------------------
    session_cookie_name: str = "elip_session"
    csrf_cookie_name: str = "elip_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    session_ttl_hours: int = 24 * 30
    # A used session is pushed out to a full TTL again at most this often.
    session_renew_after_minutes: int = 60
    # However active, a session ends this long after sign-in.
    session_absolute_max_days: int = 90

    # --- email codes ------------------------------------------------------
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5
    otp_resend_after_seconds: int = 30
    otp_max_per_email_per_hour: int = 5
    otp_max_per_ip_per_hour: int = 20

    # --- client address ---------------------------------------------------
    # X-Forwarded-For is believed only when the direct peer is one of these
    # (the web server's rewrite proxy runs on the same machine in development).
    trusted_proxies: list[str] = Field(default_factory=lambda: ["127.0.0.1", "::1"])

    # --- Google -----------------------------------------------------------
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    # Where Google sends the person back. Default: the web origin's API path.
    google_redirect_uri: str | None = None
    google_auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_token_url: str = "https://oauth2.googleapis.com/token"
    google_userinfo_url: str = "https://openidconnect.googleapis.com/v1/userinfo"
    google_state_ttl_minutes: int = 10

    # Where to send the browser after a Google sign-in, when the web app is on
    # another origin than the API. Default: the first allowed CORS origin.
    web_url: str | None = None

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def secret(self) -> bytes:
        if self.auth_secret is not None and self.auth_secret.get_secret_value():
            return self.auth_secret.get_secret_value().encode()
        if get_settings().is_production:
            raise RuntimeError("AUTH_SECRET must be set in production.")
        return _DEV_SECRET.encode()

    @property
    def cookie_secure(self) -> bool:
        """Secure cookies everywhere except local development and tests (plain http)."""
        return get_settings().app_env not in ("development", "test")

    @property
    def web_origin(self) -> str:
        if self.web_url:
            return self.web_url.rstrip("/")
        return get_settings().allowed_origins[0]

    @property
    def google_callback_url(self) -> str:
        return self.google_redirect_uri or f"{self.web_origin}/api/auth/google/callback"


@lru_cache(maxsize=1)
def get_auth_settings() -> AuthSettings:
    return AuthSettings()
