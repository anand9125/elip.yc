"""Enrichment: one fast-tier call, and nothing the posting does not state survives."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts import WorkMode
from app.jobs.connectors import Pay
from app.jobs.enrich import (
    PROMPT_VERSION,
    PURPOSE,
    apply_result,
    build_messages,
    enrich_posting,
    load_prompt,
)
from app.llm import gateway, resolve_model
from app.llm.models import LlmCall
from tests.jobs.helpers import COMPANY, fake_result, posting, use_fake_enrichment

SALARY_TEXT = (
    "Engineer. Build payment APIs in Python. The base salary range for this role is "
    "$150,000 - $180,000 per year. We work in a hybrid model, 3 days a week in the office."
)


async def test_enrich_posting_makes_one_fast_structured_call(db: AsyncSession) -> None:
    use_fake_enrichment()
    job = await enrich_posting(posting("1"), COMPANY)
    assert job.title == "Backend Engineer"
    assert job.seniority == "senior"
    assert job.work_mode == WorkMode.REMOTE
    assert job.country_codes == ["DE"]
    assert job.skills == ["Python", "Postgres"]
    rows = (await db.scalars(select(LlmCall).where(LlmCall.purpose == PURPOSE))).all()
    assert len(rows) == 1
    assert rows[0].prompt_version == PROMPT_VERSION
    assert rows[0].model == resolve_model("fast")
    assert gateway.fake_llm.requests[0].reasoning_effort == "none"


def test_prompt_file_and_messages() -> None:
    assert "unknown" in load_prompt().lower()
    messages = build_messages(posting("1", pay=Pay(1, 2, "EUR"), workplace="remote"), COMPANY)
    assert messages[0]["role"] == "system"
    assert "Board says workplace: remote" in messages[1]["content"]
    assert "Company: Acme (acme.test)" in messages[1]["content"]


def test_long_descriptions_are_clipped_head_and_tail() -> None:
    text = "start " + "x" * 20_000 + " salary at the end"
    content = build_messages(posting("1", description=text), COMPANY)[1]["content"]
    assert "start" in content and "salary at the end" in content and "[...]" in content
    assert len(content) < 7000


def test_salary_kept_only_when_quoted_and_numbers_match() -> None:
    raw = posting("1", description=SALARY_TEXT)
    good = fake_result(
        salary_min=150000, salary_max=180000, salary_currency="USD", salary_period="year",
        salary_evidence="The base salary range for this role is $150,000 - $180,000 per year.",
    )  # fmt: skip
    job = apply_result(good, raw, COMPANY)
    assert (job.salary_min, job.salary_max, job.salary_currency) == (150000, 180000, "USD")

    invented_quote = fake_result(
        salary_min=150000, salary_max=180000, salary_currency="USD", salary_period="year",
        salary_evidence="Pay is $150,000 to $180,000.",
    )  # fmt: skip
    assert apply_result(invented_quote, raw, COMPANY).salary_min is None

    wrong_numbers = fake_result(
        salary_min=160000, salary_max=180000, salary_currency="USD", salary_period="year",
        salary_evidence="$150,000 - $180,000 per year",
    )  # fmt: skip
    assert apply_result(wrong_numbers, raw, COMPANY).salary_min is None

    no_quote = fake_result(
        salary_min=150000, salary_max=180000, salary_currency="USD", salary_period="year"
    )
    assert apply_result(no_quote, raw, COMPANY).salary_min is None


def test_salary_month_is_yearly_hour_is_dropped_k_is_read() -> None:
    text = "Pay: EUR 5k - 6k per month. Or 40 USD per hour."
    raw = posting("1", description=text)
    monthly = fake_result(salary_min=5000, salary_max=6000, salary_currency="EUR",
                          salary_period="month", salary_evidence="EUR 5k - 6k per month")  # fmt: skip
    job = apply_result(monthly, raw, COMPANY)
    assert (job.salary_min, job.salary_max) == (60000, 72000)
    hourly = fake_result(salary_min=40, salary_max=40, salary_currency="USD",
                         salary_period="hour", salary_evidence="40 USD per hour")  # fmt: skip
    assert apply_result(hourly, raw, COMPANY).salary_min is None


def test_board_pay_wins_over_the_model() -> None:
    raw = posting("1", pay=Pay(100000, 120000, "GBP"))
    job = apply_result(fake_result(salary_min=1, salary_max=2, salary_currency="USD"), raw, COMPANY)
    assert (job.salary_min, job.salary_max, job.salary_currency) == (100000, 120000, "GBP")


def test_work_mode_needs_evidence_or_the_board() -> None:
    raw = posting("1", description="Build APIs in our Berlin team.", locations=["Berlin"])
    guessed = fake_result(work_mode="onsite", work_mode_evidence="Berlin")
    assert apply_result(guessed, raw, COMPANY).work_mode is None
    made_up = fake_result(work_mode="remote", work_mode_evidence="fully remote")
    assert apply_result(made_up, raw, COMPANY).work_mode is None

    stated = posting("2", description=SALARY_TEXT)
    hybrid = fake_result(work_mode="hybrid", work_mode_evidence="3 days a week in the office")
    assert apply_result(hybrid, stated, COMPANY).work_mode == WorkMode.HYBRID

    board = posting("3", description="Nothing said.", workplace="onsite")
    assert apply_result(fake_result(work_mode=None), board, COMPANY).work_mode == WorkMode.ONSITE


def test_countries_and_skills_are_cleaned() -> None:
    result = fake_result(
        country_codes=["uk", "DE", "de", "Europe"], skills=["Python", "python", " ", "Go"]
    )
    job = apply_result(result, posting("1"), COMPANY)
    assert job.country_codes == ["GB", "DE"]
    assert job.skills == ["Python", "Go"]


def test_unknown_stays_unknown() -> None:
    result = fake_result(seniority=None, role_type=None, industry=None, work_mode=None,
                         employment_type=None, country_codes=[], locations=[])  # fmt: skip
    job = apply_result(result, posting("1", locations=["Somewhere"]), COMPANY)
    assert job.seniority is None and job.role_type is None and job.work_mode is None
    assert job.industry is None  # the company has no industry either
    assert job.locations == ["Somewhere"]  # falls back to the board's places


def test_hourly_looking_board_pay_is_dropped() -> None:
    raw = posting("1", pay=Pay(30, 60, "USD"))
    assert apply_result(fake_result(), raw, COMPANY).salary_min is None


# ------------------------------------------------------------------ v2 (L2)


def test_v2_clip_keeps_office_policy_lines_from_the_cut_middle() -> None:
    from app.jobs.enrich import HEAD_CHARS, TAIL_CHARS, _clip

    filler = "We build payment systems for merchants across Europe.\n"
    middle = filler * 40 + "Location-based hybrid policy: three days a week in our office.\n"
    text = "x" * HEAD_CHARS + "\n" + middle + filler * 40 + "y" * TAIL_CHARS
    clipped = _clip(text)
    assert "Location-based hybrid policy: three days a week in our office." in clipped
    assert len(clipped) < len(text)
    plain = "x" * HEAD_CHARS + "\n" + filler * 80 + "y" * TAIL_CHARS
    assert "[...]" in _clip(plain) and "hybrid" not in _clip(plain)


def test_v2_board_location_is_evidence_for_the_work_mode() -> None:
    from app.jobs.enrich import apply_result, load_prompt

    assert "The board's location list is evidence too" in load_prompt()
    raw = posting("loc-1", description="Build APIs.", locations=["Remote - US"])
    result = fake_result(work_mode="remote", work_mode_evidence="Remote - US")
    assert apply_result(result, raw, COMPANY).work_mode is WorkMode.REMOTE


def test_a_new_prompt_version_does_not_re_enrich_unchanged_postings() -> None:
    from app.jobs.ingest import FAILED_VERSION, needs_enrichment
    from app.jobs.models import Job

    def job(**kw: object) -> Job:
        fields: dict[str, object] = {"content_hash": "h", "enriched_hash": "h", **kw}
        return Job(**fields)

    assert not needs_enrichment(job(enrichment_version="job_enrichment.v1"))
    assert needs_enrichment(job(enrichment_version="job_enrichment.v1", content_hash="new"))
    assert needs_enrichment(job(enrichment_version=None))
    assert needs_enrichment(job(enrichment_version="job_enrichment.v1:failed"))
    assert not needs_enrichment(job(enrichment_version=FAILED_VERSION))
