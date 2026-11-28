"""The company seed list: which boards we index.

The list is a data file, ``app/jobs/data/boards.json``, one entry per board::

    {"source": "greenhouse", "token": "stripe", "name": "Stripe",
     "domain": "stripe.com", "industry": "fintech", "size": "5001+"}

``domain``, ``industry`` and ``size`` are optional. Commands (see ``app.jobs.cli``):

    uv run python -m app.jobs.cli boards discover "Monzo"   # which sources have a board
    uv run python -m app.jobs.cli boards add greenhouse monzo --name Monzo --domain monzo.com
    uv run python -m app.jobs.cli boards sync               # file -> companies and job_sources
"""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import CompanySize, Industry, JobSourceKind
from app.jobs.connectors import CONNECTORS, BoardNotFoundError, make_client
from app.jobs.models import Company, JobSource

BOARDS_FILE = Path(__file__).parent / "data" / "boards.json"


@dataclass(frozen=True)
class Board:
    source: str
    token: str
    name: str
    domain: str | None = None
    industry: str | None = None
    size: str | None = None

    def __post_init__(self) -> None:
        JobSourceKind(self.source)
        if self.industry is not None:
            Industry(self.industry)
        if self.size is not None:
            CompanySize(self.size)

    @property
    def key(self) -> tuple[str, str]:
        return (self.source, self.token.lower())


def load_boards(path: Path = BOARDS_FILE) -> list[Board]:
    if not path.exists():
        return []
    return [Board(**item) for item in json.loads(path.read_text())]


def save_boards(boards: list[Board], path: Path = BOARDS_FILE) -> None:
    ordered = sorted(boards, key=lambda b: (b.name.lower(), b.source, b.token))
    rows = [{k: v for k, v in asdict(b).items() if v is not None} for b in ordered]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")


def add_board(board: Board, path: Path = BOARDS_FILE) -> bool:
    """Add ``board`` to the file. False when it is already there."""
    boards = load_boards(path)
    if board.key in {b.key for b in boards}:
        return False
    save_boards([*boards, board], path)
    return True


def token_candidates(name: str) -> list[str]:
    """Likely board tokens for a company name: "Scale AI" -> scaleai, scale-ai, scale."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"[.,'’&()]", " ", plain)
    words = [w for w in re.split(r"[^a-z0-9]+", plain) if w]
    if not words:
        return []
    trimmed = [w for w in words if w not in {"inc", "ltd", "llc", "gmbh", "the", "co"}] or words
    out = ["".join(trimmed), "-".join(trimmed)]
    if len(trimmed) > 1:
        out.append(trimmed[0])
    out.append("".join(trimmed) + "hq")
    seen: list[str] = []
    for token in out:
        if token and token not in seen:
            seen.append(token)
    return seen


@dataclass(frozen=True)
class Discovery:
    source: str
    token: str
    open_jobs: int


async def discover(
    name: str,
    *,
    tokens: list[str] | None = None,
    client: httpx.AsyncClient | None = None,
    concurrency: int = 6,
) -> list[Discovery]:
    """Probe every source for every candidate token; return the boards that exist."""
    own = client is None
    http = client or make_client()
    gate = asyncio.Semaphore(concurrency)
    candidates = tokens or token_candidates(name)

    async def probe(kind: JobSourceKind, token: str) -> Discovery | None:
        connector = CONNECTORS[kind](http)
        connector.retries = 1
        async with gate:
            try:
                count = await connector.exists(token)
            except (BoardNotFoundError, httpx.HTTPError, ValueError):
                return None
        if count is None:
            return None
        return Discovery(kind.value, token, count)

    try:
        found = await asyncio.gather(
            *(probe(kind, token) for kind in CONNECTORS for token in candidates)
        )
    finally:
        if own:
            await http.aclose()
    return [d for d in found if d is not None]


async def sync_boards(session: AsyncSession, boards: list[Board] | None = None) -> dict[str, int]:
    """Make sure every board in the file has a company and a ``job_sources`` row.

    Idempotent. Companies are matched by domain, else by name (case-insensitive).
    """
    boards = load_boards() if boards is None else boards
    companies = list((await session.scalars(select(Company))).all())
    by_domain = {c.domain: c for c in companies if c.domain}
    by_name = {c.name.lower(): c for c in companies}
    sources = {
        (s.kind, (s.board_token or "").lower()): s
        for s in (await session.scalars(select(JobSource))).all()
    }
    added_companies = added_sources = 0
    for board in boards:
        company = (by_domain.get(board.domain) if board.domain else None) or by_name.get(
            board.name.lower()
        )
        if company is None:
            company = Company(
                name=board.name, domain=board.domain, industry=board.industry, size=board.size
            )
            session.add(company)
            await session.flush()
            added_companies += 1
            if company.domain:
                by_domain[company.domain] = company
            by_name[company.name.lower()] = company
        else:
            company.industry = company.industry or board.industry
            company.size = company.size or board.size
        if board.key not in sources:
            source = JobSource(company_id=company.id, kind=board.source, board_token=board.token)
            session.add(source)
            sources[board.key] = source
            added_sources += 1
    await session.flush()
    return {
        "boards": len(boards),
        "companies_added": added_companies,
        "sources_added": added_sources,
    }
