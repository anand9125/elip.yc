"""Who is making the request.

A signed-in browser sends the session cookie (see :mod:`app.core.auth_sessions`).
Cookie-authenticated writes (POST, PUT, PATCH, DELETE) must also send the
CSRF header, or they get 403 ``csrf_failed``.

Other modules use:

- ``Depends(get_current_user)``: 401 when nobody is signed in;
- ``Depends(get_optional_user)``: the user or None;
- ``Depends(require_role(UserRole.COMPANY_MEMBER))``: 403 for other roles;
- :func:`ensure_owner` / :func:`is_owner_or_admin`: 404 when the row is not
  the caller's, so its existence is not revealed.

In development and tests a request can also act as a user by sending a header::

    X-Dev-User: <user id or email>
    X-Dev-Role: candidate | company_member | admin     (optional, default candidate)

An email that has no user yet creates one. The override is off in production
and whenever ``DEV_AUTH_ENABLED`` is false.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import UserRole
from app.core.auth_config import get_auth_settings
from app.core.auth_models import User
from app.core.auth_sessions import csrf_ok, lookup_session, set_session_cookies
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import BadRequestError, ForbiddenError, NotFoundError, UnauthorizedError

DEV_USER_HEADER = "X-Dev-User"
DEV_ROLE_HEADER = "X-Dev-Role"


class CurrentUser(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: uuid.UUID
    email: str
    name: str | None = None
    role: UserRole


LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})


def dev_auth_allowed(request: Request | None = None) -> bool:
    """The development header is honoured only in development and tests (L3).

    In development it must also come from this machine, so an API left running
    with the default ``APP_ENV`` on an open port does not let anyone act as anyone.
    """
    settings = get_settings()
    if not settings.dev_auth_enabled or settings.app_env not in ("development", "test"):
        return False
    if settings.app_env == "development" and request is not None:
        peer = request.client.host if request.client else None
        return peer in LOOPBACK
    return True


async def _dev_user(session: AsyncSession, identifier: str, role_header: str | None) -> CurrentUser:
    identifier = identifier.strip()
    try:
        role = UserRole(role_header.strip()) if role_header else UserRole.CANDIDATE
    except ValueError as exc:
        raise BadRequestError(f"Unknown role in {DEV_ROLE_HEADER}.") from exc

    user: User | None
    try:
        user_id = uuid.UUID(identifier)
    except ValueError:
        if "@" not in identifier:
            raise BadRequestError(f"{DEV_USER_HEADER} must be a user id or an email.") from None
        email = identifier.lower()
        user = await session.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            user = User(email=email, name=email.split("@")[0], role=role.value)
            session.add(user)
            await session.flush()
    else:
        user = await session.get(User, user_id)
        if user is None:
            raise UnauthorizedError("No user with that id.")
    if not user.is_active:
        raise UnauthorizedError("This account is disabled.")
    return CurrentUser.model_validate(user)


async def get_optional_user(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session, scope="function")],
    x_dev_user: Annotated[str | None, Header(alias=DEV_USER_HEADER)] = None,
    x_dev_role: Annotated[str | None, Header(alias=DEV_ROLE_HEADER)] = None,
) -> CurrentUser | None:
    """The signed-in user, or None.

    Order: the development header (when allowed), then the session cookie.
    A session that is due for renewal gets a fresh cookie on this response.
    """
    if x_dev_user and dev_auth_allowed(request):
        return await _dev_user(session, x_dev_user, x_dev_role)
    token = request.cookies.get(get_auth_settings().session_cookie_name)
    if not token:
        return None
    found = await lookup_session(session, token)
    if found is None:
        return None
    if not csrf_ok(request):
        raise ForbiddenError(
            "This request is missing its security token. Reload the page and try again.",
            code="csrf_failed",
        )
    if found.renewed:
        set_session_cookies(response, token, found.session.expires_at, csrf_token=None)
    return CurrentUser.model_validate(found.user)


async def get_current_user(
    user: Annotated[CurrentUser | None, Depends(get_optional_user)],
) -> CurrentUser:
    """Dependency for every protected route. Raises 401 when nobody is signed in."""
    if user is None:
        raise UnauthorizedError()
    return user


def require_role(*roles: UserRole) -> Callable[[CurrentUser], Awaitable[CurrentUser]]:
    """Dependency factory: the user must have one of ``roles`` (admins always pass)."""

    async def _check(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
        if user.role is not UserRole.ADMIN and user.role not in roles:
            raise ForbiddenError()
        return user

    return _check


def is_owner_or_admin(user: CurrentUser, owner_id: uuid.UUID | None) -> bool:
    return user.role is UserRole.ADMIN or (owner_id is not None and owner_id == user.id)


def ensure_owner(user: CurrentUser, owner_id: uuid.UUID | None) -> None:
    """Raise 404 unless ``user`` owns the row (or is an admin).

    404, not 403, so a caller cannot learn that someone else's row exists.
    """
    if not is_owner_or_admin(user, owner_id):
        raise NotFoundError()


def ensure_owned[T](user: CurrentUser, row: T | None, owner_id_attr: str = "user_id") -> T:
    """Return ``row`` when it exists and belongs to ``user``; 404 otherwise."""
    if row is None:
        raise NotFoundError()
    ensure_owner(user, getattr(row, owner_id_attr, None))
    return row
