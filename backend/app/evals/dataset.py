"""Golden datasets: versioned JSON files under ``backend/fixtures/golden/<suite>/``.

A dataset file is ``dataset.v<N>.json``::

    {"suite": "match", "version": "v1", "created": "...", "guide": "GUIDE.md",
     "cases": [{"id": "...", "tags": [...], "input": {...}, "expected": {...}}]}

A changed label is a new file with a higher ``N``; a run stores the version
it used, so two runs are comparable only when their versions are equal.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import BACKEND_ROOT

GOLDEN_ROOT = BACKEND_ROOT / "fixtures" / "golden"


class DatasetError(ValueError):
    pass


@dataclass(frozen=True)
class Case:
    id: str
    input: dict[str, Any]
    expected: dict[str, Any]
    tags: list[str] = field(default_factory=list)
    partial: bool = False  # only the fields present in ``expected`` are scored for accuracy
    notes: str | None = None


@dataclass(frozen=True)
class Dataset:
    suite: str
    version: str
    path: Path
    cases: list[Case]
    sha256: str  # of the file, so an edited file with an unchanged version is caught

    def select(
        self,
        *,
        ids: list[str] | None = None,
        tags: list[str] | None = None,
        limit: int | None = None,
    ) -> list[Case]:
        cases = self.cases
        if ids:
            missing = sorted(set(ids) - {c.id for c in cases})
            if missing:
                raise DatasetError(f"no such case(s) in {self.suite} {self.version}: {missing}")
            wanted = set(ids)
            cases = [c for c in cases if c.id in wanted]
        if tags:
            cases = [c for c in cases if set(tags) & set(c.tags)]
        return cases[:limit] if limit else cases


def dataset_path(path: str, version: str) -> Path:
    """``path`` is a directory under ``fixtures/golden`` (or absolute); ``version`` is ``v<N>``."""
    base = Path(path)
    if not base.is_absolute():
        base = GOLDEN_ROOT / base
    return base / f"dataset.{version}.json"


def load_dataset(path: str, version: str) -> Dataset:
    file = dataset_path(path, version)
    if not file.is_file():
        versions = sorted(p.name for p in file.parent.glob("dataset.v*.json"))
        raise DatasetError(f"dataset {file} not found; available: {versions}")
    raw = file.read_bytes()
    data = json.loads(raw)
    if data.get("version") != version:
        raise DatasetError(f"{file} says version {data.get('version')!r}, expected {version!r}")
    cases = [
        Case(
            id=c["id"],
            input=c["input"],
            expected=c["expected"],
            tags=list(c.get("tags", [])),
            partial=bool(c.get("partial", False)),
            notes=c.get("notes"),
        )
        for c in data["cases"]
    ]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise DatasetError(f"{file} has duplicate case ids")
    return Dataset(data["suite"], version, file, cases, hashlib.sha256(raw).hexdigest())
