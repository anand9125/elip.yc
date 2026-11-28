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
