"""Signed links in the request email: ``<intro id>.<expires unix>.<signature>``.

They carry no decision: the link opens a confirm step, and the decision is
POSTed with the same token. They stop working when the request expires.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from datetime import UTC, datetime

from app.core.auth_config import get_auth_settings

_PURPOSE = b"introduction-respond:v1:"


class TokenError(Exception):
    def __init__(self, code: str) -> None:  # "invalid_token" | "token_expired"
        super().__init__(code)
        self.code = code


def _signature(intro_id: uuid.UUID, expires: int) -> str:
    message = _PURPOSE + intro_id.bytes + str(expires).encode()
    digest = hmac.new(get_auth_settings().secret, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:18]).decode().rstrip("=")


def make_token(intro_id: uuid.UUID, expires_at: datetime) -> str:
    expires = int(expires_at.timestamp())
    return f"{intro_id.hex}.{expires}.{_signature(intro_id, expires)}"


def read_token(token: str, now: datetime | None = None) -> uuid.UUID:
    """The introduction id. Raises ``TokenError`` when tampered with or expired."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise TokenError("invalid_token")
    head, exp, signature = parts
    try:
        intro_id = uuid.UUID(hex=head)
        expires = int(exp)
    except ValueError:
        raise TokenError("invalid_token") from None
    if not signature or not hmac.compare_digest(signature, _signature(intro_id, expires)):
        raise TokenError("invalid_token")
    if (now or datetime.now(UTC)).timestamp() >= expires:
        raise TokenError("token_expired")
    return intro_id
