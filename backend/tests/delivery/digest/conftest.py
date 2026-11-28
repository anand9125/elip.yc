"""Fixtures for the digest: people, kept matches, senders and a fake SMTP server."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import MatchStatus
from app.core.auth_models import User
from app.core.email import ConsoleEmailSender, EmailMessage
from app.jobs.models import Job
from app.matching.models import Match
from app.people.models import Profile


async def make_person(
    session: AsyncSession, email: str, country: str | None = None
) -> tuple[uuid.UUID, uuid.UUID]:
    """A user and a bare profile. Returns (user id, profile id)."""
    user = User(email=email, name=email.split("@")[0])
    session.add(user)
    await session.flush()
    profile = Profile(
        user_id=user.id, full_name=f"{email.split('@')[0].title()} Test", country=country
    )
    session.add(profile)
    await session.flush()
    return user.id, profile.id


async def add_kept(
    session: AsyncSession, profile_id: uuid.UUID, job_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    """Kept matches for ``job_ids``, best first (descending score). Returns match ids."""
    ids = []
    for n, job_id in enumerate(job_ids):
        m = Match(
            profile_id=profile_id,
            job_id=job_id,
            status=MatchStatus.KEPT.value,
            label="fit",
            score=0.9 - n * 0.05,
            headline_reason=f'Reason {n} [profile: "x"]',
            reasons=[],
            gaps=[f'Gap {n} [job: "y"]'],
            to_check=[f"Check {n}"] if n % 2 == 0 else [],
        )
        session.add(m)
        await session.flush()
        ids.append(m.id)
    return ids


async def open_job_ids(session: AsyncSession, n: int) -> list[uuid.UUID]:
    rows = await session.scalars(
        select(Job.id).where(Job.closed_at.is_(None)).order_by(Job.id).limit(n)
    )
    return list(rows.all())


@pytest.fixture
async def jobs_seeded(db: AsyncSession) -> AsyncSession:
    from scripts.seed import seed

    await seed()
    return db


@pytest.fixture
def console() -> ConsoleEmailSender:
    return ConsoleEmailSender(default_sender="digest@test.local")


class FailingSender:
    def __init__(self) -> None:
        self.attempts = 0

    async def send(self, message: EmailMessage) -> None:
        self.attempts += 1
        raise ConnectionRefusedError("provider down")


@dataclass
class FakeSmtp:
    """A tiny SMTP server: enough of RFC 5321 for smtplib's send_message."""

    host: str = "127.0.0.1"
    port: int = 0
    refuse_mail: bool = False
    messages: list[bytes] = field(default_factory=list)
    envelopes: list[tuple[str, list[str]]] = field(default_factory=list)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        async def reply(line: str) -> None:
            writer.write((line + "\r\n").encode())
            await writer.drain()

        await reply("220 fake ESMTP")
        sender, rcpts = "", []
        while line := await reader.readline():
            cmd = line.decode().strip()
            verb = cmd.split(" ", 1)[0].upper()
            if verb in ("EHLO", "HELO"):
                await reply("250 fake")
            elif verb == "MAIL":
                if self.refuse_mail:
                    await reply("451 try again later")
                    continue
                sender = cmd.split(":", 1)[1].strip()
                await reply("250 OK")
            elif verb == "RCPT":
                rcpts.append(cmd.split(":", 1)[1].strip())
                await reply("250 OK")
            elif verb == "DATA":
                await reply("354 go ahead")
                data = b""
                while (chunk := await reader.readline()) != b".\r\n":
                    data += chunk
                self.messages.append(data)
                self.envelopes.append((sender, rcpts))
                await reply("250 queued")
            elif verb == "RSET":
                await reply("250 OK")
            elif verb == "QUIT":
                await reply("221 bye")
                break
            else:
                await reply("502 not implemented")
        writer.close()


@pytest.fixture
async def fake_smtp() -> AsyncIterator[FakeSmtp]:
    fake = FakeSmtp()
    server = await asyncio.start_server(fake.handle, fake.host, 0)
    fake.port = server.sockets[0].getsockname()[1]
    async with server:
        yield fake
