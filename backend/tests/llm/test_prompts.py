"""The prompt registry."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.llm import prompts
from app.llm.prompts import PromptNotFoundError


@pytest.fixture
def root(tmp_path: Path) -> Path:
    directory = tmp_path / "mod" / "prompts"
    directory.mkdir(parents=True)
    (directory / "judge.v1.md").write_text("one {name}\n")
    (directory / "judge.v2.md").write_text("two\n")
    (directory / "judge.v10.md").write_text("ten\n")
    (directory / "other.v1.md").write_text("x")
    (directory / "notes.md").write_text("ignored")
    return tmp_path


def test_latest_version_is_the_highest_number(root: Path) -> None:
    prompt = prompts.load("mod", "judge", root=root)
    assert (prompt.version, prompt.text, prompt.version_tag) == (10, "ten", "judge.v10")


def test_a_named_version(root: Path) -> None:
    prompt = prompts.load("mod", "judge", 1, root=root)
    assert prompt.text == "one {name}"
    assert prompt.render(name="Asha") == "one Asha"


def test_list_versions_and_prompts(root: Path) -> None:
    assert prompts.list_versions("mod", "judge", root=root) == [1, 2, 10]
    assert prompts.list_prompts("mod", root=root) == {"judge": [1, 2, 10], "other": [1]}
    assert prompts.list_versions("nomod", "judge", root=root) == []


def test_missing_version_names_what_exists(root: Path) -> None:
    with pytest.raises(PromptNotFoundError, match=r"no version 3.*\[1, 2, 10\]"):
        prompts.load("mod", "judge", 3, root=root)


def test_missing_prompt_and_bad_names(root: Path) -> None:
    with pytest.raises(PromptNotFoundError, match="no prompt 'nope'"):
        prompts.load("mod", "nope", root=root)
    with pytest.raises(PromptNotFoundError, match="bad"):
        prompts.load("../etc", "judge", root=root)
    with pytest.raises(PromptNotFoundError, match="bad"):
        prompts.load("mod", "judge.v1", root=root)


def test_the_evals_prompts_load() -> None:
    assert prompts.load("evals", "baseline_judge").version_tag == "baseline_judge.v1"
    assert "rubric" in prompts.load("evals", "reason_judge").text
