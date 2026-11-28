from __future__ import annotations

import pytest

from app import llm
from app.delivery.tailoring.drafting import PURPOSE, draft_edits
from app.delivery.tailoring.grounding import ground_edits
from app.delivery.tailoring.grounding import profile_text as render_profile
from app.delivery.tailoring.schemas import RawEdit
from tests.delivery.tailoring.helpers import (
    HONEST_BULLET,
    HONEST_SKILLS,
    HONEST_SUMMARY,
    asha,
    honest_draft,
    job,
    mixed_draft,
)


def _ground(*edits: RawEdit, gaps: list[str] | None = None):  # type: ignore[no-untyped-def]
    profile = asha()
    return ground_edits(
        list(edits),
        profile=profile,
        resume_text=render_profile(profile),
        job=job(),
        gaps=gaps or [],
    )


async def test_a_model_that_invents_an_employer_a_number_and_a_skill_loses_all_three() -> None:
    llm.fake_llm.on_structured(PURPOSE, mixed_draft())
    profile = asha()
    result = await draft_edits(profile, render_profile(profile), job(), ["Go"], [])
    assert [e.section for e in result.edits] == ["summary", "experience"]
    assert {e.before for e in result.edits} == {HONEST_SUMMARY.before, HONEST_BULLET.before}
    rules = {d.rule: d.reason for d in result.dropped}
    assert set(rules) == {"new_name", "new_number", "new_skill"}
    assert "Stripe" in rules["new_name"]
    assert "12" in rules["new_number"]
    assert "typescript" in rules["new_skill"]
    assert result.prompt_version == "draft.v1"


async def test_honest_edits_are_all_kept() -> None:
    llm.fake_llm.on_structured(PURPOSE, honest_draft())
    profile = asha()
    result = await draft_edits(profile, render_profile(profile), job())
    assert len(result.edits) == 3
    assert result.dropped == []
    assert result.edits[1].experience_index == 0 and result.edits[1].bullet_index == 1


def test_before_must_be_profile_text() -> None:
    kept, dropped = _ground(
        RawEdit(section="summary", before="Ten years at Google.", after="Ten years.", reason="x")
    )
    assert kept == [] and dropped[0].rule == "before_not_found"


def test_an_edit_that_changes_nothing_is_dropped() -> None:
    same = HONEST_SUMMARY.model_copy(
        update={"after": "comfortable owning a system, from design to on-call"}
    )
    kept, dropped = _ground(same)
    assert kept == [] and dropped[0].rule == "no_change"


def test_wrong_indices_are_corrected_from_the_text() -> None:
    moved = HONEST_BULLET.model_copy(update={"experience_index": 1, "bullet_index": 0})
    kept, _ = _ground(moved)
    assert (kept[0].experience_index, kept[0].bullet_index) == (0, 1)


@pytest.mark.parametrize(
    ("after", "rule"),
    [
        ("Comfortable owning a system from design to on-call for twenty services.", "new_number"),
        ("Comfortable owning a system from design to on-call since March.", "new_number"),
        ("Comfortable owning a system from design to on-call, with an MBA.", "new_name"),
        ("Comfortable owning a system from design to on-call as engineering director.", "new_name"),
        (
            "Comfortable owning a system from design to on-call on Kubernetes and Elasticsearch.",
            "new_skill",
        ),
        ("Comfortable owning a system from design to on-call, with usability work.", "gap"),
    ],
)
def test_each_kind_of_new_fact_is_dropped(after: str, rule: str) -> None:
    edit = HONEST_SUMMARY.model_copy(update={"after": after})
    kept, dropped = _ground(edit, gaps=["No usability testing or visual design experience."])
    assert kept == [], after
    assert dropped[0].rule == rule, dropped[0]


def test_numbers_from_elsewhere_in_the_profile_are_allowed() -> None:
    edit = HONEST_SUMMARY.model_copy(
        update={
            "after": "Comfortable owning a system from design to on-call at 1,800 transactions per second."
        }
    )
    kept, _ = _ground(edit)
    assert len(kept) == 1


def test_skills_may_be_reordered_but_not_changed() -> None:
    kept, _ = _ground(HONEST_SKILLS)
    assert kept[0].after.startswith("Go, Kubernetes")
    added = HONEST_SKILLS.model_copy(update={"after": HONEST_SKILLS.after + ", TypeScript"})
    removed = HONEST_SKILLS.model_copy(update={"after": "Go, Kubernetes"})
    same = HONEST_SKILLS.model_copy(update={"after": HONEST_SKILLS.before})
    for edit, rule in ((added, "skills_changed"), (removed, "skills_changed"), (same, "no_change")):
        kept, dropped = _ground(edit)
        assert kept == [] and dropped[0].rule == rule


def test_two_edits_on_the_same_text_keep_the_first() -> None:
    second = HONEST_BULLET.model_copy(
        update={"after": HONEST_BULLET.after.replace("ran", "operated")}
    )
    kept, dropped = _ground(HONEST_BULLET, second)
    assert len(kept) == 1 and dropped[0].rule == "duplicate"


def test_the_pronoun_i_is_not_a_name() -> None:
    edit = HONEST_SUMMARY.model_copy(
        update={"after": "Comfortable owning a system I designed, from design to on-call."}
    )
    kept, dropped = _ground(edit)
    assert len(kept) == 1, dropped
