"""Email one-time codes.

Rules:
- six digits, from ``secrets``;
- stored as ``HMAC-SHA256(AUTH_SECRET, email:code)``, never in clear;
- valid for ``otp_ttl_minutes`` (10), used once;
- a new code replaces the older ones for that email;
- the code locks after ``otp_max_attempts`` (5) wrong tries: the sixth try is
  refused even when it is right;
- requesting is limited per email (one per ``otp_resend_after_seconds``,
  ``otp_max_per_email_per_hour``) and per IP (``otp_max_per_ip_per_hour``).

Requesting a code never says whether the email has an account: the same
answer and the same email go out either way. The user is created on the
first successful verification.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.enums import AuthProvider, UserRole
from app.core.auth_config import get_auth_settings
from app.core.auth_models import AuthIdentity, OtpCode, User
from app.core.config import get_settings
from app.core.email import EmailMessage, get_email_sender
from app.core.email_layout import Action, Code, EmailLayout, Paragraph, layout_message, product_name
from app.core.errors import AppError, RateLimitedError


class CodeRejectedError(AppError):
    status_code = 400
    code = "invalid_code"
    default_message = "That code is not right. Check it and try again."


def now() -> datetime:
    return datetime.now(UTC)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_code(email: str, code: str) -> str:
    key = get_auth_settings().secret
    return hmac.new(key, f"{normalize_email(email)}:{code}".encode(), hashlib.sha256).hexdigest()


def generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


@dataclass(frozen=True)
class CodeRequested:
    expires_in_seconds: int
    resend_after_seconds: int


async def _check_rate_limits(db: AsyncSession, email: str, ip_address: str | None) -> None:
    settings = get_auth_settings()
    current = now()
    hour_ago = current - timedelta(hours=1)

    latest = await db.scalar(select(func.max(OtpCode.created_at)).where(OtpCode.email == email))
    if latest is not None:
        wait = settings.otp_resend_after_seconds - (current - latest).total_seconds()
        if wait > 0:
            raise RateLimitedError(
                "A code was just sent. Wait a moment before asking for another.",
                details={"retry_after_seconds": int(wait) + 1},
            )
    per_email = await db.scalar(
        select(func.count()).where(OtpCode.email == email, OtpCode.created_at > hour_ago)
    )
    if (per_email or 0) >= settings.otp_max_per_email_per_hour:
        raise RateLimitedError(
            "Too many codes for this email. Try again in an hour.",
            details={"retry_after_seconds": 3600},
        )
    if ip_address:
        per_ip = await db.scalar(
            select(func.count()).where(
                OtpCode.ip_address == ip_address, OtpCode.created_at > hour_ago
            )
        )
        if (per_ip or 0) >= settings.otp_max_per_ip_per_hour:
            raise RateLimitedError(
                "Too many sign-in requests from this network. Try again later.",
                details={"retry_after_seconds": 3600},
            )


def code_email(email: str, code: str) -> EmailMessage:
    """The sign-in code email, in the shared layout."""
    settings = get_auth_settings()
    name = product_name(get_settings())
    return layout_message(
        EmailLayout(
            title=f"Your {name} sign-in code",
            preheader=f"{code} works once and expires in {settings.otp_ttl_minutes} minutes.",
            blocks=[
                Paragraph("Enter this code on the sign-in page:"),
                Code(code),
                Paragraph(
                    f"It works once and expires in {settings.otp_ttl_minutes} minutes.",
                    muted=True,
                ),
            ],
            action=Action("Open the sign-in page", f"{settings.web_origin}/sign-in"),
            footer="If you did not ask for it, you can ignore this email.",
            product_name=name,
        ),
        to=email,
        subject=f"{code} is your {name} sign-in code",
        tags={"kind": "sign_in_code"},
    )


async def request_code(db: AsyncSession, email: str, *, ip_address: str | None) -> CodeRequested:
    settings = get_auth_settings()
    email = normalize_email(email)
    await _check_rate_limits(db, email, ip_address)

    current = now()
    # Older live codes for this email stop working.
    await db.execute(
        update(OtpCode)
        .where(OtpCode.email == email, OtpCode.consumed_at.is_(None))
        .values(consumed_at=current)
    )
    code = generate_code()
    db.add(
        OtpCode(
            email=email,
            code_hash=hash_code(email, code),
            expires_at=current + timedelta(minutes=settings.otp_ttl_minutes),
            ip_address=ip_address,
        )
    )
    await db.flush()

    await get_email_sender().send(code_email(email, code))
    return CodeRequested(
        expires_in_seconds=settings.otp_ttl_minutes * 60,
        resend_after_seconds=settings.otp_resend_after_seconds,
    )


async def verify_code(db: AsyncSession, email: str, code: str) -> User:
    """Check the code and return the user, creating it on first sign-in.

    A wrong try is committed before the error is raised, so the attempt
    counts even though the request fails.
    """
    settings = get_auth_settings()
    email = normalize_email(email)
    code = code.strip()
    row = await db.scalar(
        select(OtpCode)
        .where(OtpCode.email == email)
        .order_by(OtpCode.created_at.desc(), OtpCode.id.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None:
        raise CodeRejectedError(
            "There is no code for this email. Ask for a new one.", code="no_code"
        )
    if row.consumed_at is not None:
        raise CodeRejectedError("That code was already used. Ask for a new one.", code="code_used")
    if row.expires_at <= now():
        raise CodeRejectedError("That code has expired. Ask for a new one.", code="code_expired")
    if row.attempts >= settings.otp_max_attempts:
        raise CodeRejectedError("Too many wrong tries. Ask for a new code.", code="code_locked")

    if not hmac.compare_digest(row.code_hash, hash_code(email, code)):
        row.attempts += 1
        left = settings.otp_max_attempts - row.attempts
        await db.commit()
        if left <= 0:
            raise CodeRejectedError("Too many wrong tries. Ask for a new code.", code="code_locked")
        raise CodeRejectedError(
            f"That code is not right. {left} {'try' if left == 1 else 'tries'} left.",
            details={"attempts_left": left},
        )

    row.consumed_at = now()
    return await find_or_create_user(db, email, provider=AuthProvider.EMAIL_OTP, subject=email)


async def find_or_create_user(
    db: AsyncSession,
    email: str,
    *,
    provider: AuthProvider,
    subject: str,
    name: str | None = None,
) -> User:
    """The user for this identity: by identity, else by verified email, else new."""
    email = normalize_email(email)
    identity = await db.scalar(
        select(AuthIdentity).where(
            AuthIdentity.provider == provider.value, AuthIdentity.subject == subject
        )
    )
    user: User | None = None
    if identity is not None:
        user = await db.get(User, identity.user_id)
    if user is None:
        user = await db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        user = User(email=email, name=name, role=UserRole.CANDIDATE.value)
        db.add(user)
        await db.flush()
    elif name and not user.name:
        user.name = name
    if identity is None:
        db.add(AuthIdentity(user_id=user.id, provider=provider.value, subject=subject))
        await db.flush()
    return user
