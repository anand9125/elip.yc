"""The seed list: the data file, adding a board, discovery, syncing to the database."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.jobs import boards
from app.jobs.cli import main as cli_main
from app.jobs.models import Company, JobSource
from tests.jobs.helpers import board_fixture


def test_seed_list_has_400_real_boards_across_three_sources() -> None:
    seed = boards.load_boards()
    assert len(seed) >= 400
    assert len({b.key for b in seed}) == len(seed)
    sources = Counter(b.source for b in seed)
    assert set(sources) == {"greenhouse", "lever", "ashby"}
    assert len({b.name for b in seed}) >= 300


def test_token_candidates() -> None:
    assert boards.token_candidates("Scale AI") == ["scaleai", "scale-ai", "scale", "scaleaihq"]
    assert boards.token_candidates("Hims & Hers")[0] == "himshers"
    assert boards.token_candidates("Ualá")[0] == "uala"
    assert boards.token_candidates("Acme, Inc.")[0] == "acme"
    assert boards.token_candidates("!!!") == []


def test_add_board_to_a_file(tmp_path: Path) -> None:
    path = tmp_path / "boards.json"
    board = boards.Board("lever", "cred", "CRED", domain="cred.club", industry="fintech")
    assert boards.add_board(board, path) is True
    assert boards.add_board(boards.Board("lever", "CRED", "Cred again"), path) is False
    assert boards.load_boards(path) == [board]


def test_board_values_are_checked() -> None:
    with pytest.raises(ValueError):
        boards.Board("workday", "x", "X")
    with pytest.raises(ValueError):
        boards.Board("lever", "x", "X", industry="not-an-industry")


async def test_discover_probes_every_source() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "ashbyhq" in url and url.endswith("/linear"):
            return httpx.Response(200, json=board_fixture("ashby-linear.json"))
        if "lever.co" in url and "/linear?" in url:
            return httpx.Response(200, json=[])  # Lever answers [] for any token
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        found = await boards.discover("Linear", client=client)
    assert {(d.source, d.token, d.open_jobs) for d in found} == {
        ("ashby", "linear", 3),
        ("lever", "linear", 0),
    }


async def test_sync_is_idempotent(db: AsyncSession) -> None:
    seed = [
        boards.Board("greenhouse", "acme", "Acme", domain="acme.test", industry="saas"),
        boards.Board("ashby", "acme", "Acme", domain="acme.test"),
        boards.Board("lever", "other", "Other"),
    ]
    first = await boards.sync_boards(db, seed)
    await db.commit()
    assert first == {"boards": 3, "companies_added": 2, "sources_added": 3}
    second = await boards.sync_boards(db, seed)
    assert second["companies_added"] == 0 and second["sources_added"] == 0
    assert await db.scalar(select(func.count()).select_from(Company)) == 2
    assert await db.scalar(select(func.count()).select_from(JobSource)) == 3


def test_cli_add_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "boards.json"
    monkeypatch.setattr(boards, "BOARDS_FILE", path)
    monkeypatch.setattr(
        "app.jobs.boards.add_board", lambda board, p=path: boards.save_boards([board], p) or True
    )
    code = cli_main(["boards", "add", "greenhouse", "acme", "--name", "Acme", "--no-check"])
    assert code == 0
    assert "added greenhouse:acme" in capsys.readouterr().out
    assert boards.load_boards(path)[0].token == "acme"
