"""Digest settings, unsubscribe and notification routes, under ``/api/delivery``."""

from __future__ import annotations

import html
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import CurrentUser, ensure_owner, get_current_user
from app.core.db import get_session
from app.core.errors import BadRequestError
from app.delivery.digest import notifications, schedule
from app.delivery.digest.models import DigestSettings
from app.delivery.digest.tokens import read_token
from app.delivery.digest.zones import is_valid_zone
from app.people import service as people_service

router = APIRouter(tags=["delivery"])

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
User = Annotated[CurrentUser, Depends(get_current_user)]


class DigestSettingsView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    profile_id: uuid.UUID
    enabled: bool
    hour: int
    timezone: str
    next_due_at: datetime


class DigestSettingsUpdate(BaseModel):
    enabled: bool | None = None
    hour: int | None = Field(default=None, ge=0, le=23)
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        if value is not None and not is_valid_zone(value):
            raise ValueError("Unknown time zone. Use an IANA name such as Europe/Berlin.")
        return value


class NotificationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    read_at: datetime | None
    created_at: datetime


class UnreadCount(BaseModel):
    unread: int


class MarkedRead(BaseModel):
    marked: int


async def _settings_for(
    session: AsyncSession, user: CurrentUser, profile_id: uuid.UUID
) -> DigestSettings:
    profile = await people_service.get_profile(session, profile_id)
    ensure_owner(user, profile.user_id)
    return await schedule.get_or_create_settings(
        session, profile_id, profile.country, datetime.now(UTC)
    )


@router.get("/profiles/{profile_id}/digest/settings", response_model=DigestSettingsView)
async def get_digest_settings(
    profile_id: uuid.UUID, session: Session, user: User
) -> DigestSettings:
    """The person's digest settings: on or off, the hour and the time zone."""
    return await _settings_for(session, user, profile_id)


@router.patch("/profiles/{profile_id}/digest/settings", response_model=DigestSettingsView)
async def update_digest_settings(
    profile_id: uuid.UUID, body: DigestSettingsUpdate, session: Session, user: User
) -> DigestSettings:
    """Change any of on or off, the hour (0 to 23, local) and the time zone (IANA name)."""
    row = await _settings_for(session, user, profile_id)
    if body.enabled is not None:
        row.enabled = body.enabled
    if body.hour is not None:
        row.hour = body.hour
    if body.timezone is not None:
        row.timezone = body.timezone
    schedule.reschedule(row, datetime.now(UTC))
    await session.flush()
    return row


async def _unsubscribe(session: AsyncSession, token: str) -> None:
    profile_id = read_token(token)
    if profile_id is None:
        raise BadRequestError("This unsubscribe link is not valid.", code="invalid_token")
    profile = await people_service.get_profile(session, profile_id)
    row = await schedule.get_or_create_settings(
        session, profile_id, profile.country, datetime.now(UTC)
    )
    row.enabled = False


_DONE_PAGE = (
    "<!doctype html><html><body style='font-family:Arial,sans-serif;max-width:480px;"
    "margin:40px auto'><p>You will not get the morning email any more.</p>"
    "<p>You can turn it back on in your settings.</p></body></html>"
)

# L3: the email link only opens this page. Mail scanners and link previews
# fetch every link with GET, so a GET must never change anything.
_CONFIRM_PAGE = (
    "<!doctype html><html><body style='font-family:Arial,sans-serif;max-width:480px;"
    "margin:40px auto'><p>Stop the morning email?</p>"
    "<form method='post' action='/api/delivery/digest/unsubscribe?token={token}'>"
    "<input type='hidden' name='confirm' value='1'>"
    "<button type='submit'>Stop the morning email</button></form>"
    "<p>You can turn it back on in your settings.</p></body></html>"
)


@router.get("/digest/unsubscribe", response_class=HTMLResponse)
async def unsubscribe_page(token: Annotated[str, Query()]) -> HTMLResponse:
    """The link in the email: a confirm page. It changes nothing; the button POSTs."""
    if read_token(token) is None:
        raise BadRequestError("This unsubscribe link is not valid.", code="invalid_token")
    return HTMLResponse(_CONFIRM_PAGE.format(token=html.escape(token, quote=True)))


@router.post(
    "/digest/unsubscribe",
    status_code=204,
    response_class=Response,
    responses={200: {"content": {"text/html": {}}}},
)
async def unsubscribe_one_click(
    request: Request, session: Session, token: Annotated[str, Query()]
) -> Response:
    """Turn the digest off: RFC 8058 one-click (``List-Unsubscribe-Post``, 204), or
    the confirm page's button (``confirm=1``, the done page)."""
    await _unsubscribe(session, token)
    confirmed = False
    if "form" in request.headers.get("content-type", ""):
        confirmed = (await request.form()).get("confirm") == "1"
    if confirmed:
        return HTMLResponse(_DONE_PAGE)
    return Response(status_code=204)


@router.get("/notifications", response_model=list[NotificationView])
async def list_notifications(
    session: Session,
    user: User,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Any]:
    """The signed-in user's notifications, newest first."""
    return await notifications.list_for_user(
        session, user.id, unread_only=unread_only, limit=limit, offset=offset
    )


@router.get("/notifications/unread-count", response_model=UnreadCount)
async def count_unread(session: Session, user: User) -> UnreadCount:
    return UnreadCount(unread=await notifications.unread_count(session, user.id))


@router.post("/notifications/{notification_id}/read", status_code=204)
async def read_one(notification_id: uuid.UUID, session: Session, user: User) -> None:
    await notifications.mark_read(session, user.id, notification_id)


@router.post("/notifications/read-all", response_model=MarkedRead)
async def read_all(session: Session, user: User) -> MarkedRead:
    return MarkedRead(marked=await notifications.mark_all_read(session, user.id))
