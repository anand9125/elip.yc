"""The intake: one fast call, and code that keeps unknown unknown."""

from __future__ import annotations

from app import llm
from app.companies.roles import intake
from app.companies.roles.schemas import RoleIntake
from tests.companies.roles.conftest import BACKEND_ROLE, INTAKE_REPLY


def _reply(**change: object) -> RoleIntake:
    return RoleIntake.model_validate({**INTAKE_REPLY, **change})


def test_a_quoted_salary_is_kept() -> None:
    fields = intake.apply_intake(_reply(), BACKEND_ROLE)
    assert (fields.salary_min, fields.salary_max, fields.salary_currency) == (
        4500000,
        6000000,
        "INR",
    )
    assert fields.country_codes == ["IN"] and fields.title == "Senior Backend Engineer, Payments"


def test_a_salary_the_text_does_not_state_is_dropped() -> None:
    text = "We need a backend engineer in Bengaluru who knows Python."
    fields = intake.apply_intake(_reply(salary_quote="INR 45 lakh"), text)
    assert fields.salary_min is None and fields.salary_max is None
    assert fields.salary_currency is None
    no_quote = intake.apply_intake(_reply(salary_quote=None), BACKEND_ROLE)
    assert no_quote.salary_min is None


def test_bad_country_codes_and_extra_skills_are_cleaned() -> None:
    fields = intake.apply_intake(
        _reply(country_codes=["in", "UK", "India", "IN"], skills=[f"s{i}" for i in range(30)]),
        BACKEND_ROLE,
    )
    assert fields.country_codes == ["IN", "GB"]
    assert len(fields.skills) == 15


async def test_structure_role_makes_one_fast_call() -> None:
    fields = await intake.structure_role(BACKEND_ROLE)
    calls = [r for r in llm.fake_llm.requests if r.purpose == intake.PURPOSE]
    assert len(calls) == 1
    assert fields.work_mode is not None and fields.work_mode.value == "hybrid"
    assert intake.load_prompt().version_tag == "role_intake.v1"
