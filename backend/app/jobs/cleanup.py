"""HTML to plain text, and small text helpers shared by the connectors."""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from typing import Any

from bs4 import BeautifulSoup

_BLOCKS = [
    "p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
    "tr", "section", "table", "blockquote",
]  # fmt: skip


def html_to_text(markup: str | None) -> str:
    """Plain text, one line per block element. Inline tags do not break a sentence.

    Greenhouse returns HTML-escaped HTML, so the markup is unescaped first.
    """
    if not markup:
        return ""
    soup = BeautifulSoup(html.unescape(markup), "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for tag in soup.find_all("br"):
        tag.replace_with("\n")
    for tag in soup.find_all("li"):
        tag.insert(0, "- ")
    for tag in soup.find_all(_BLOCKS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in soup.get_text("").splitlines()]
    return "\n".join(line for line in lines if line and line != "-")


def parse_timestamp(value: Any) -> datetime | None:
    """Epoch milliseconds (Lever) or an ISO 8601 string, as aware UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def split_locations(value: str | None, limit: int = 12) -> list[str]:
    """``"London; Remote - UK"`` -> ``["London", "Remote - UK"]``."""
    if not value:
        return []
    parts = re.split(r"\s*(?:;|\||\bor\b| • )\s*", value)
    seen: list[str] = []
    for part in parts:
        part = part.strip(" ,")
        if part and part not in seen:
            seen.append(part)
    return seen[:limit]


def dedupe_strings(values: list[str], limit: int = 12) -> list[str]:
    out: list[str] = []
    for value in values:
        value = value.strip()
        if value and value.lower() not in {v.lower() for v in out}:
            out.append(value)
    return out[:limit]
