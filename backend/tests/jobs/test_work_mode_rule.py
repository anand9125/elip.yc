"""The deterministic work-mode rule: fills only plain statements, never guesses."""

from __future__ import annotations

import json

import pytest

from app.contracts import WorkMode
from app.jobs.work_mode_rule import GOLDEN, RULE_VERSION, fill, infer_work_mode, measure


@pytest.mark.parametrize(
    ("locations", "text", "expected"),
    [
        (["Remote - India"], "Build services.", WorkMode.REMOTE),
        (["Bengaluru"], "Great team.\n#LI-Hybrid", WorkMode.HYBRID),
        (["Dublin"], "#LI-Onsite", WorkMode.ONSITE),
        (["Berlin"], "You will work 3 days a week in the office.", WorkMode.HYBRID),
        (["Austin"], "Expect five days a week in our Austin office.", WorkMode.ONSITE),
        (
            ["X"],
            "This is a hybrid role, working two days per week from the office.",
            WorkMode.HYBRID,
        ),
        (["X"], "This role is fully remote.", WorkMode.REMOTE),
    ],
)
def test_plain_statements_are_filled(locations: list[str], text: str, expected: WorkMode) -> None:
    hit = infer_work_mode(locations, text)
    assert hit is not None and hit.work_mode is expected
    assert hit.fact()["version"] == RULE_VERSION and hit.fact()["evidence"]


@pytest.mark.parametrize(
    ("locations", "text"),
    [
        (["London"], "A city alone says nothing."),
        # The tag contradicts the text: office on Mondays.
        (["Paris"], "We work from our offices on Mondays and Thursdays.\n#LI-Onsite"),
        # A company-wide boilerplate, not this job's arrangement.
        (["NYC"], "Enjoy a flexible hybrid work model that balances remote focus."),
        # "hybrid role" about the work, not the place.
        (["Dublin"], "This is a hybrid role at the intersection of engineering and data."),
        # Two signals that disagree.
        (["Remote"], "This is a hybrid role with 3 days a week in the office."),
        # The board itself is unsure.
        (["In-Office", "Remote India"], "Build things."),
        (["Remote-Friendly US"], "Location-based hybrid policy: we expect staff in an office."),
    ],
)
def test_unclear_postings_are_left_alone(locations: list[str], text: str) -> None:
    assert infer_work_mode(locations, text) is None


def test_fill_never_overwrites_a_known_value() -> None:
    assert fill(WorkMode.ONSITE, ["Remote"], "#LI-Remote") is None
    assert fill(None, ["Remote"], "") is not None


def test_no_wrong_value_on_the_enrichment_golden_set() -> None:
    cases = json.loads((GOLDEN / "dataset.v1.json").read_text())["cases"]
    result = measure(cases)
    assert result["wrong"] == 0 and result["fired_where_golden_is_null"] == 0
    assert result["correct"] >= 8
