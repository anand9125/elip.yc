"""What a company may read: no contact details, no salary floor, no person's own words."""

from __future__ import annotations

from app.companies.roles.privacy import company_safe, private_terms, scrub_text
from app.contracts import PreferenceData

ASHA_SALARY = PreferenceData.model_validate(
    {
        "kind": "preference",
        "dimension": "salary",
        "operator": "gte",
        "value": {"amount": 4500000, "currency": "INR"},
        "statement": "I'd like at least 45 lakhs a year as base.",
    }
)


def test_scrub_removes_emails_phones_and_links() -> None:
    text = "Mail a.b@x.io, call +91 98765 43210, see https://x.dev or github.com/me. 2019-2021."
    out = scrub_text(text)
    assert "@" not in out and "98765" not in out and "x.dev" not in out and "github" not in out
    assert "2019-2021" in out


def test_salary_floor_spellings() -> None:
    terms = private_terms([ASHA_SALARY], ["razorpay.com"], "Senior engineer")
    assert {"4500000", "45,00,000", "45 lakh", "45 lakhs", "razorpay"} <= set(terms)
    # The company's own stated number is not private.
    assert "4500000" not in private_terms([ASHA_SALARY], [], "Pay: 4500000 to 6000000")


def test_company_safe_drops_the_floor_and_the_persons_words() -> None:
    out = company_safe(
        headline_reason="Strong backend fit, and the pay clears your 45 lakh floor.",
        reasons=[
            'Eight years of backend work [profile: "eight years building ledgers"]',
            'Wants platform work [preference: "I\'d love to work on platform or developer"]',
            'Pay is fine [preference: "I\'d like at least 45 lakhs a year as base."]',
        ],
        gaps=[],
        to_check=["Base not stated; you need at least 45 lakh.", "Check notice period."],
        appeal="Platform work, which they asked for; they left Razorpay over burnout.",
        preferences=[ASHA_SALARY],
        blocked_domains=["razorpay.com"],
        job_text="Senior backend engineer",
    )
    assert out["reasons"] == [
        'Eight years of backend work [profile: "eight years building ledgers"]',
        "Wants platform work",
    ]
    assert out["to_check"] == ["Check notice period."]
    assert out["appeal"] is None
    assert "45" not in out["headline_reason"]
