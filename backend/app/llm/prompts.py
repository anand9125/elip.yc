"""The prompt registry: prompts are versioned files, and the version goes on every call.

A prompt lives at ``backend/app/<module>/prompts/<name>.v<N>.md``. A changed
prompt is a new file with a higher ``N``; old files stay, so an old eval run
can still be explained. Use it like this::

    from app.llm import prompts

    prompt = prompts.load("matching", "judge")          # the highest version
    prompt = prompts.load("matching", "judge", version=2)
    await llm.structured(msgs, JudgeVerdict, purpose="match.judge",
                         prompt_version=prompt.version_tag)   # "judge.v2"
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from app.llm.errors import LlmConfigError

APP_ROOT = Path(__file__).resolve().parents[1]
_FILE = re.compile(r"^(?P<name>[a-z0-9_\-]+)\.v(?P<version>[1-9][0-9]*)\.md$")
_NAME = re.compile(r"^[a-z0-9_\-]+$")


class PromptNotFoundError(LlmConfigError):
    """The module, the prompt or the requested version does not exist."""


@dataclass(frozen=True)
class Prompt:
    module: str
    name: str
    version: int
    text: str
    path: Path

    @property
    def version_tag(self) -> str:
        """What to pass as ``prompt_version``: ``"<name>.v<N>"``."""
        return f"{self.name}.v{self.version}"

    def render(self, **values: str) -> str:
        """Fill ``{placeholders}``. A placeholder without a value raises ``KeyError``.

        ``{product_name}`` defaults to the public name from settings (B48: prompts
        never hard-code a product name)."""
        if "product_name" not in values:
            from app.core.config import get_settings

            values = {**values, "product_name": get_settings().public_name}
        return self.text.format(**values)


def _directory(module: str, root: Path | None) -> Path:
    if not _NAME.match(module):
        raise PromptNotFoundError(f"bad module name {module!r}")
    return (root or APP_ROOT) / module / "prompts"


def list_versions(module: str, name: str, *, root: Path | None = None) -> list[int]:
    """Every version of a prompt that exists, lowest first. Empty if there is none."""
    directory = _directory(module, root)
    if not directory.is_dir():
        return []
    versions = []
    for path in directory.iterdir():
        match = _FILE.match(path.name)
        if match and match["name"] == name:
            versions.append(int(match["version"]))
    return sorted(versions)


def list_prompts(module: str, *, root: Path | None = None) -> dict[str, list[int]]:
    """Every prompt in a module and its versions."""
    directory = _directory(module, root)
    found: dict[str, list[int]] = {}
    if directory.is_dir():
        for path in directory.iterdir():
            match = _FILE.match(path.name)
            if match:
                found.setdefault(match["name"], []).append(int(match["version"]))
    return {name: sorted(v) for name, v in sorted(found.items())}


def load(module: str, name: str, version: int | None = None, *, root: Path | None = None) -> Prompt:
    """The prompt's text and version. ``version=None`` means the highest one.

    Raises ``PromptNotFoundError`` naming what exists when the prompt or the
    version is missing.
    """
    if not _NAME.match(name):
        raise PromptNotFoundError(f"bad prompt name {name!r}")
    versions = list_versions(module, name, root=root)
    directory = _directory(module, root)
    if not versions:
        raise PromptNotFoundError(f"no prompt {name!r} in {directory}")
    chosen = versions[-1] if version is None else version
    if chosen not in versions:
        raise PromptNotFoundError(
            f"prompt {name!r} has no version {chosen} in {directory}; versions: {versions}"
        )
    path = directory / f"{name}.v{chosen}.md"
    return Prompt(module, name, chosen, path.read_text(encoding="utf-8").strip(), path)
