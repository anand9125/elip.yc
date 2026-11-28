"""The two types of the memory interface (kept here, not in contracts)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.contracts import PreferenceRecord


class MemoryMessage(BaseModel):
    """One earlier turn of the conversation, as context for extraction."""

    role: Literal["user", "assistant"]
    content: str


class MemoryUpdate(BaseModel):
    """What one message changed in the person's memory.

    ``created`` holds new rows (including the new row of a replacement),
    ``closed`` the rows that stopped being active (replaced or dropped).
    ``clarify`` is a question to ask when the statement was too vague to
    store. ``learned`` has one short sentence per change, for the chat.
    """

    created: list[PreferenceRecord] = Field(default_factory=list)
    closed: list[PreferenceRecord] = Field(default_factory=list)
    clarify: str | None = None
    learned: list[str] = Field(default_factory=list)
