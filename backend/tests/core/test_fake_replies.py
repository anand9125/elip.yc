"""The e2e's canned replies: a parse that returns the fixture person, a judge that keeps."""

from __future__ import annotations

from app.core import fake_replies
from app.matching.judge import JudgeOutput
from app.people.grounding import RawResume


def test_parse_reply_returns_the_fixture_person() -> None:
    reply = fake_replies.parse_reply(
        [{"role": "user", "content": "Resume text:\n\nAsha Rao\nasha.rao@example.com\n..."}]
    )
    raw = RawResume.model_validate(reply)
    assert raw.contact.full_name == "Asha Rao"
    assert raw.experiences and raw.education and len(raw.skills) > 3
    unknown = RawResume.model_validate(
        fake_replies.parse_reply([{"role": "user", "content": "nobody@nowhere.test"}])
    )
    assert unknown.experiences == [] and unknown.contact.email == "nobody@nowhere.test"


def test_judge_reply_is_a_valid_kept_verdict() -> None:
    content = (
        "## Profile (source `profile`)\nSenior backend engineer\n\n## Rules (source `preference`)\n"
        "(none)\n\n## Not settled by the job data\n- work mode not stated\n\n"
        "## Job (source `job`)\nTitle: Backend Engineer\nCompany: Acme"
    )
    out = JudgeOutput.model_validate(
        fake_replies.judge_reply([{"role": "user", "content": content}])
    )
    assert out.status.value == "kept" and out.to_check == ["work mode not stated"]
    assert out.reasons[0].quote == "Senior backend engineer"


def test_memory_reply_stores_hard_sentences_and_closes_on_a_change_of_mind() -> None:
    from app.agent.memory.extract import RawExtraction, build_messages, check

    msgs = build_messages("I want a staff role. I will never work in crypto.", [], [])
    raw = RawExtraction.model_validate(fake_replies.memory_reply(msgs))
    assert [o.statement for o in raw.operations] == ["I will never work in crypto."]
    checked = check(raw, "I want a staff role. I will never work in crypto.", [])
    assert len(checked.operations) == 1 and checked.dropped == []

    content = "Remembered now:\np1: dealbreaker | other ...\n\nRecent conversation:\n(none)\n\n"
    content += "NEW MESSAGE from the person:\nI changed my mind, crypto is fine."
    closed = RawExtraction.model_validate(
        fake_replies.memory_reply([{"role": "user", "content": content}])
    )
    assert closed.operations[0].action == "close" and closed.operations[0].target == "p1"


def test_agent_round_interviews_then_calls_get_matches_and_answers_from_it() -> None:
    from app.agent.toolbox import specs
    from app.llm import tools

    hello = fake_replies.agent_round(
        [{"role": "system", "content": "x"}, {"role": "user", "content": "hi"}], specs()
    )
    assert isinstance(hello[0], str) and "1. **What you want next**" in hello[0]

    items: list[tools.Item] = [{"role": "user", "content": "show my matches"}]
    first = fake_replies.agent_round(items, specs())
    assert isinstance(first[0], tools.ToolCall) and first[0].name == "get_matches"
    items += [
        tools.tool_call_item(first[0]),
        tools.tool_result_item("fake-get-matches", {"ok": True, "result": {"matches": [{}, {}]}}),
    ]
    assert fake_replies.agent_round(items, specs()) == [
        "You have 2 kept matches. The cards show each one."
    ]

    noted = fake_replies.agent_round(
        [
            {"role": "system", "content": '- learned: Noted a dealbreaker: "no crypto".'},
            {"role": "user", "content": "no crypto"},
        ],
        specs(),
    )
    assert noted == ['Got it. Noted a dealbreaker: "no crypto". Tell me if that is wrong.']


def test_tailor_reply_gives_grounded_edits_and_one_that_grounding_drops() -> None:
    from app.delivery.tailoring.grounding import ground_edits
    from app.delivery.tailoring.schemas import RawDraft
    from tests.delivery.tailoring.helpers import asha, job

    profile, posting = asha(), job()
    from app.delivery.tailoring.drafting import build_messages, load_prompt

    msgs = build_messages(profile, "", posting, [], [], load_prompt())
    raw = RawDraft.model_validate(fake_replies.tailor_reply(msgs))
    kept, dropped = ground_edits(raw.edits, profile=profile, resume_text="", job=posting)
    assert {e.section for e in kept} == {"summary", "experience", "skills"}
    assert [d.rule for d in dropped] == ["new_name"]
