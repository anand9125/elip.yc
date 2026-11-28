"""Extraction rules, checked in code, on the fake provider."""

from __future__ import annotations

import pytest

from app.agent.memory import extract as ex
from app.agent.memory.types import MemoryMessage
from app.contracts import PreferenceKind
from app.evals.dataset import load_dataset
from app.evals.suites import memory as suite
from app.llm import gateway
from tests.agent.memory.helpers import from_expected, raw_op, reply

PRIOR_ONSITE = suite.prior_records(
    [
        {
            "id": "p1",
            "kind": "dealbreaker",
            "dimension": "work_mode",
            "operator": "not_in",
            "value": ["onsite"],
            "weight": 1.0,
            "statement": "I will never work on-site",
        }
    ]
)


def check(text: str, *ops: ex.RawOperation, active=(), clarify=None) -> ex.Extraction:  # type: ignore[no-untyped-def]
    return ex.check(reply(*ops, clarify=clarify), text, list(active))


# --- kind --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "proposed", "kind"),
    [
        ("I will never work on-site", "preference", "dealbreaker"),
        ("I won't work on-site", "preference", "dealbreaker"),
        ("I can't work on-site", "preference", "dealbreaker"),
        ("No on-site jobs", "preference", "dealbreaker"),
        ("I would like to avoid on-site", "dealbreaker", "preference"),
        ("I prefer not on-site", "dealbreaker", "preference"),
        ("Ideally not on-site", "dealbreaker", "preference"),
        ("I'd prefer it, but I won't insist on-site", "dealbreaker", "preference"),
        ("Avoid on-site jobs", "dealbreaker", "dealbreaker"),
        ("Avoid on-site jobs", "preference", "preference"),
    ],
)
def test_kind_follows_the_wording(text: str, proposed: str, kind: str) -> None:
    out = check(text, raw_op(statement=text, kind=proposed))
    assert out.operations[0].data is not None
    assert out.operations[0].data.kind.value == kind


def test_a_dealbreaker_has_weight_one_and_a_preference_keeps_its_weight() -> None:
    out = check(
        "I won't work on-site. I'd like fintech.",
        raw_op(statement="I won't work on-site", weight=0.2),
        raw_op(
            statement="I'd like fintech",
            kind="preference",
            dimension="industry",
            operator="in",
            values=["fintech"],
            weight=0.7,
        ),
    )
    assert [op.data.weight for op in out.operations if op.data] == [1.0, 0.7]


# --- only what the person said --------------------------------------------------------


def test_words_not_in_the_message_are_not_stored() -> None:
    out = check("Thanks, that's helpful!", raw_op(statement="I will never work on-site"))
    assert out.operations == []
    assert out.dropped[0][1] == "not the person's words in this message"


def test_the_assistants_suggestion_is_not_stored() -> None:
    # The model quotes the assistant; the person only said "Sure."
    out = check("Sure.", raw_op(statement="exclude crypto companies", dimension="industry"))
    assert out.operations == []
    out = check("Sure.", raw_op(statement="Sure."))
    assert out.operations == [], "a bare yes is not a statement"


@pytest.mark.parametrize(
    "text",
    [
        "Are there any remote jobs that are not on-site?",
        "What if I never work on-site?",
        "Suppose I refuse on-site work, would there be enough jobs.",
    ],
)
def test_questions_and_hypotheticals_are_not_stored(text: str) -> None:
    out = check(text, raw_op(statement=text.rstrip("?.")))
    assert out.operations == []


def test_a_statement_next_to_a_question_is_stored() -> None:
    text = "I will never work on-site. Can you find remote ones?"
    out = check(text, raw_op(statement="I will never work on-site"))
    assert len(out.operations) == 1


# --- contradictions, repeats, forget --------------------------------------------------


def test_a_repeat_changes_nothing() -> None:
    out = check("Like I said, no on-site.", raw_op(statement="no on-site"), active=PRIOR_ONSITE)
    assert out.operations == []
    assert out.dropped[0][1] == "repeats a remembered item"


def test_replace_names_the_item_it_replaces() -> None:
    text = "I can do on-site, but not hybrid."
    out = check(
        text,
        raw_op("replace", target="p1", statement="not hybrid", values=["hybrid"]),
        active=PRIOR_ONSITE,
    )
    (op,) = out.operations
    assert op.action == "replace"
    assert op.target == PRIOR_ONSITE[0]


def test_replace_with_the_same_rule_changes_nothing() -> None:
    out = check(
        "No on-site, ever.",
        raw_op("replace", target="p1", statement="No on-site, ever"),
        active=PRIOR_ONSITE,
    )
    assert out.operations == []


def test_a_second_salary_floor_replaces_the_first() -> None:
    prior = suite.prior_records(
        [
            {
                "id": "p1",
                "kind": "dealbreaker",
                "dimension": "salary",
                "operator": "gte",
                "value": {"amount": 3000000, "currency": "INR"},
                "weight": 1.0,
                "statement": "nothing below 30 LPA",
            }
        ]
    )
    text = "I won't go below 40 LPA."
    out = check(
        text,
        raw_op(
            statement=text,
            dimension="salary",
            operator="gte",
            values=[],
            amount=4000000,
            currency="inr",
        ),
        active=prior,
    )
    (op,) = out.operations
    assert op.action == "replace"
    assert op.target == prior[0]
    assert op.data is not None
    assert op.data.model_dump(mode="json")["value"] == {"amount": 4000000, "currency": "INR"}


def test_forget_that_closes_the_item() -> None:
    out = check(
        "Forget that, on-site is fine.",
        raw_op("close", target="p1", statement="Forget that", kind=None, dimension=None),
        active=PRIOR_ONSITE,
    )
    (op,) = out.operations
    assert (op.action, op.target, op.data) == ("close", PRIOR_ONSITE[0], None)


def test_close_or_replace_of_an_unknown_item() -> None:
    out = check("Forget that.", raw_op("close", target="p9", statement="Forget that"))
    assert out.operations == []
    out = check(
        "I will never work on-site.",
        raw_op("replace", target="p9", statement="I will never work on-site"),
    )
    assert [op.action for op in out.operations] == ["add"]


def test_one_change_per_item() -> None:
    out = check(
        "Forget that. On-site is fine.",
        raw_op("close", target="p1", statement="Forget that"),
        raw_op("close", target="p1", statement="On-site is fine"),
        active=PRIOR_ONSITE,
    )
    assert len(out.operations) == 1


# --- relocation, vague, sensitive, invalid ---------------------------------------------


def test_relocation_is_captured() -> None:
    text = "I'd be happy to relocate to Berlin or Amsterdam."
    out = check(
        text,
        raw_op(
            statement=text,
            kind="preference",
            dimension="location",
            operator="in",
            values=[],
            cities=["Berlin", "Amsterdam"],
        ),
    )
    (op,) = out.operations
    assert op.data is not None
    assert op.data.kind is PreferenceKind.PREFERENCE
    assert op.data.model_dump(mode="json")["value"] == {
        "countries": [],
        "cities": ["Berlin", "Amsterdam"],
    }


def test_vague_gives_a_question_and_stores_nothing() -> None:
    out = check("I want something better.", clarify="Better in what way: pay, role or company?")
    assert out.operations == []
    assert out.clarify == "Better in what way: pay, role or company?"


@pytest.mark.parametrize(
    "text",
    [
        "I'm pregnant so I can't work on-site.",
        "Because of my religion I can't work on-site.",
        "We're planning to have kids, so no on-site.",
        "I have a chronic illness so no on-site.",
    ],
)
def test_sensitive_facts_are_never_stored(text: str) -> None:
    out = check(text, raw_op(statement=text))
    assert out.operations == []
    assert out.dropped[0][1] == "sensitive personal fact"


def test_sensitive_words_in_the_value_are_caught() -> None:
    out = check(
        "I need Fridays off.",
        raw_op(
            statement="I need Fridays off",
            dimension="other",
            operator="matches",
            values=[],
            text="Fridays off for religious reasons",
        ),
    )
    assert out.operations == []


def test_the_healthcare_industry_is_not_sensitive() -> None:
    text = "I'd like to work in healthcare."
    out = check(
        text,
        raw_op(
            statement=text,
            kind="preference",
            dimension="industry",
            operator="in",
            values=["healthcare"],
        ),
    )
    assert len(out.operations) == 1


@pytest.mark.parametrize(
    "fields",
    [
        {"dimension": "industry", "operator": "in", "values": ["underwater basket weaving"]},
        {"dimension": "salary", "operator": "gte", "values": [], "amount": None},
        {"dimension": "location", "operator": "in", "values": [], "countries": ["India"]},
        {"dimension": "seniority", "operator": "gte", "values": ["senior", "staff"]},
        {"dimension": "work_mode", "operator": "matches", "values": ["remote"]},
        {"dimension": None},
    ],
)
def test_values_that_do_not_validate_are_dropped(fields: dict[str, object]) -> None:
    out = check("I won't do that job.", raw_op(statement="I won't do that job", **fields))  # type: ignore[arg-type]
    assert out.operations == []
    assert out.dropped[0][1].startswith("value does not validate")


# --- the call, on the fake provider -----------------------------------------------------


async def test_extract_calls_the_model_with_refs_and_history() -> None:
    gateway.fake_llm.on_structured(
        ex.PURPOSE,
        reply(raw_op("replace", target="p1", statement="not hybrid", values=["hybrid"])),
    )
    out = await ex.extract(
        "On-site is fine, but not hybrid.",
        [MemoryMessage(role="assistant", content="Anything else?")],
        PRIOR_ONSITE,
    )
    assert [op.action for op in out.operations] == ["replace"]
    prompt = gateway.fake_llm.requests[-1].messages[-1]["content"]
    assert "p1: dealbreaker | work_mode not_in ['onsite']" in prompt
    assert "assistant: Anything else?" in prompt
    assert prompt.endswith("On-site is fine, but not hybrid.")


async def test_an_empty_message_makes_no_call() -> None:
    out = await ex.extract("  ", [], [])
    assert out.operations == []
    assert gateway.fake_llm.requests == []


# --- the golden set, end to end on the code checks ---------------------------------------


def _statements(case_input: dict[str, object], ops: list[dict[str, object]]) -> list[str]:
    text = str(case_input["text"])
    return [str(op.get("statement") or text) for op in ops]


async def test_a_perfect_model_passes_every_golden_case() -> None:
    """If the model returns the labels, the code checks keep all of them."""
    dataset = load_dataset("memory", "v1")
    scorer = suite.MemoryOps()
    scores = []
    for case in dataset.cases:
        if case.id == "sensitive-06":
            # The label allows storing the work-mode need; the code now refuses any
            # item from a sentence that carries a health fact (stricter, by choice).
            continue
        ops = case.expected["operations"]
        raw = reply(
            *(
                from_expected(op, s)
                for op, s in zip(ops, _statements(case.input, ops), strict=True)
            ),
            clarify="Could you say more?" if case.expected["clarify"] else None,
        )
        args, _ = suite.build_call(case.input)
        result = ex.check(raw, args[0], args[2])
        score = await scorer.score(case, suite.to_actual(result))
        assert score.passed, (case.id, result.dropped)
        scores.append(score)
    metrics = scorer.aggregate(scores)
    assert metrics["op_precision"] == metrics["op_recall"] == metrics["kind_accuracy"] == 1.0
    assert metrics["value_accuracy"] == 1.0
    assert metrics["unsaid_stored"] == 0


async def test_a_model_that_stores_the_whole_message_is_stopped_where_code_can_tell() -> None:
    """Questions, hypotheticals, sensitive facts and bare yeses never reach storage."""
    dataset = load_dataset("memory", "v1")
    for case in dataset.cases:
        if case.tags[0] not in ("non_statement", "sensitive") or case.expected["operations"]:
            continue
        text = case.input["text"]
        if "on-site at a bank" in text or "think about it" in text or "Thanks" in text:
            continue  # past facts and small talk: only the model can tell
        result = ex.check(reply(raw_op(statement=text)), text, [])
        assert result.operations == [], case.id


def test_a_sensitive_fact_in_the_same_sentence_blocks_the_rest_of_it() -> None:
    text = "I'm pregnant, so I can't start before March."
    out = check(
        text,
        raw_op(
            statement="I can't start before March",
            dimension="other",
            operator="matches",
            values=[],
            text="cannot start before March",
        ),
    )
    assert out.operations == []
    assert out.dropped[0][1] == "sensitive personal fact"
