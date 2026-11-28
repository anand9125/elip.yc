"""Signed unsubscribe tokens: ``<profile id>.<signature>``. They do not expire."""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid

from app.core.auth_config import get_auth_settings

_PURPOSE = b"digest-unsubscribe:v1:"


def _signature(profile_id: uuid.UUID) -> str:
    digest = hmac.new(
        get_auth_settings().secret, _PURPOSE + profile_id.bytes, hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest[:18]).decode().rstrip("=")


def make_token(profile_id: uuid.UUID) -> str:
    return f"{profile_id.hex}.{_signature(profile_id)}"


def read_token(token: str) -> uuid.UUID | None:
    """The profile id in a valid token, or None when it is malformed or tampered with."""
    head, _, signature = token.strip().partition(".")
    try:
        profile_id = uuid.UUID(hex=head)
    except ValueError:
        return None
    if not signature or not hmac.compare_digest(signature, _signature(profile_id)):
        return None
    return profile_id
