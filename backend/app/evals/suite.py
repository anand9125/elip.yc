"""Suite configs: one TOML file per suite in ``app/evals/suites/``.

A suite names its dataset and version, the target to run (a dotted
``module:function`` path to an async function), a stub target of the same
shape, the adapter that turns a case into the target's arguments, the
scorers, the thresholds and the concurrency. See ``suites/match.toml``.
"""

from __future__ import annotations

import hashlib
import importlib
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUITES_DIR = Path(__file__).resolve().parent / "suites"


class SuiteError(ValueError):
    pass


@dataclass(frozen=True)
class Threshold:
    metric: str
    min: float | None = None
    max: float | None = None
    why: str = ""

    def check(self, value: Any) -> bool | None:
        """True or False; None when the metric is missing or not a number."""
        if not isinstance(value, int | float) or isinstance(value, bool):
            return None
        if self.min is not None and value < self.min:
            return False
        return not (self.max is not None and value > self.max)

    def describe(self) -> str:
        if self.min is not None and self.max is not None:
            return f"{self.min}..{self.max}"
        return f">= {self.min}" if self.min is not None else f"<= {self.max}"


@dataclass(frozen=True)
class ScorerSpec:
    name: str  # a key in app.evals.scorers.SCORERS
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Suite:
    name: str
    description: str
    dataset: str
    dataset_version: str
    target: str
    stub_target: str
    adapter: str
    scorers: list[ScorerSpec]
    thresholds: list[Threshold]
    concurrency: int
    timeout_seconds: float
    path: Path
    sha256: str


def load_suite(name: str, *, directory: Path | None = None) -> Suite:
    path = (directory or SUITES_DIR) / f"{name}.toml"
    if not path.is_file():
        raise SuiteError(f"no suite {name!r}; available: {list_suites(directory=directory)}")
    raw = path.read_bytes()
    data = tomllib.loads(raw.decode("utf-8"))
    try:
        return Suite(
            name=data["name"],
            description=data.get("description", ""),
            dataset=data["dataset"]["path"],
            dataset_version=data["dataset"]["version"],
            target=data["target"]["path"],
            stub_target=data["target"]["stub"],
            adapter=data["target"]["adapter"],
            scorers=[ScorerSpec(s["name"], dict(s.get("params", {}))) for s in data["scorers"]],
            thresholds=[
                Threshold(metric, t.get("min"), t.get("max"), t.get("why", ""))
                for metric, t in data.get("thresholds", {}).items()
            ],
            concurrency=int(data.get("concurrency", 4)),
            timeout_seconds=float(data.get("timeout_seconds", 120)),
            path=path,
            sha256=hashlib.sha256(raw).hexdigest(),
        )
    except KeyError as exc:
        raise SuiteError(f"{path}: missing key {exc}") from exc


def list_suites(*, directory: Path | None = None) -> list[str]:
    return sorted(p.stem for p in (directory or SUITES_DIR).glob("*.toml"))


def resolve(path: str) -> Callable[..., Any]:
    """``"package.module:function"`` to the function. Raises ImportError or AttributeError."""
    module_name, _, attr = path.partition(":")
    if not attr:
        raise SuiteError(f"target {path!r} must look like 'package.module:function'")
    obj: Any = importlib.import_module(module_name)
    for part in attr.split("."):
        obj = getattr(obj, part)
    if not callable(obj):
        raise SuiteError(f"{path} is not callable")
    return obj  # type: ignore[no-any-return]
