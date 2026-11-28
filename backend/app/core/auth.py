"""Who is making the request.

Sign-in is built by P1-S5, which replaces :func:`get_current_user`. Until
then, and afterwards in development and tests, a request can act as a user by
sending a header::

    X-Dev-User: <user id or email>
    X-Dev-Role: candidate | company_member | admin     (optional, default candidate)

An email that has no user yet creates one. The override is off in production
and whenever ``DEV_AUTH_ENABLED`` is false.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Header
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import UserRole
from app.core.auth_models import User
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import BadRequestError, ForbiddenError, UnauthorizedError

DEV_USER_HEADER = "X-Dev-User"
DEV_ROLE_HEADER = "X-Dev-Role"


class CurrentUser(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: uuid.UUID
    email: str
    name: str | None = None
    role: UserRole


def dev_auth_allowed() -> bool:
    settings = get_settings()
    return settings.dev_auth_enabled and not settings.is_production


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
    session: Annotated[AsyncSession, Depends(get_session)],
    x_dev_user: Annotated[str | None, Header(alias=DEV_USER_HEADER)] = None,
    x_dev_role: Annotated[str | None, Header(alias=DEV_ROLE_HEADER)] = None,
) -> CurrentUser | None:
    """The signed-in user, or None. P1-S5 adds the session cookie here."""
    if x_dev_user and dev_auth_allowed():
        return await _dev_user(session, x_dev_user, x_dev_role)
    return None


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
