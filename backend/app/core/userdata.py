"""Shared plumbing for each module's ``export_for_user`` and ``delete_for_user`` (B37).

Every module that keeps rows about a person exposes, in its ``service.py``::

    async def export_for_user(session, user_id) -> dict[str, Any]
    async def delete_for_user(session, user_id) -> Deletion

``export_for_user`` returns the module's categories as plain JSON values.
``delete_for_user`` deletes the module's rows in the caller's session (it never
commits) and returns the stored files and folders to remove once the
transaction has committed. ``app.core.account`` calls only those functions.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import Base

# Columns that are secrets of the system, not data about the person.
SKIP_COLUMNS = frozenset({"token_hash", "code_hash", "embedding"})


@dataclass
class Deletion:
    """What a module's ``delete_for_user`` left for after the commit."""

    files: list[str] = field(default_factory=list)  # file-store keys
    folders: list[str] = field(default_factory=list)  # file-store folders to remove when empty
    entity_ids: list[uuid.UUID] = field(default_factory=list)  # ids audit rows may point at

    def add(self, other: Deletion) -> None:
        self.files += other.files
        self.folders += other.folders
        self.entity_ids += other.entity_ids


def plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return value


def row(obj: Base, skip: set[str] | None = None) -> dict[str, Any]:
    omit = SKIP_COLUMNS | (skip or set())
    return {
        c.key: plain(getattr(obj, c.key)) for c in obj.__mapper__.column_attrs if c.key not in omit
    }


async def rows(session: AsyncSession, stmt: Any, skip: set[str] | None = None) -> list[Any]:
    return [row(r, skip) for r in (await session.scalars(stmt)).all()]
