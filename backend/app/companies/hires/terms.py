"""The published fee terms as named settings, and the pure date and money rules.

Every number in the "Money" section of ``00-context.md`` is a field of
:class:`HireTerms` (environment prefix ``HIRES_``). Every window is inclusive:
the last day named is still inside it.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class HireTerms(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HIRES_", extra="ignore")

    fee_rate: Decimal = Decimal("0.10")  # of first-year base salary, base only
    invoice_due_days: int = 14  # after the offer signed date
    refund_window_months: int = 3  # from the start date
    refund_report_days: int = 14  # after the leaving date
    prior_contact_months: int = 6  # contact in the months before the introduction
    claim_window_business_days: int = 10  # from the introduction
    introduction_validity_months: int = 12  # an introduction carries the fee this long
    hire_report_days: int = 30  # after the offer signed date; later reports are flagged
    invoice_prefix: str = "INV"  # B48: neutral; set HIRES_INVOICE_PREFIX to change


@lru_cache
def get_terms() -> HireTerms:
    return HireTerms()


# Reasons for leaving that make a hire eligible for a refund.
REFUNDABLE_REASONS = frozenset({"resigned", "performance", "conduct"})


def compute_fee(base_salary: int, rate: Decimal) -> int:
    """``rate`` times ``base_salary``, in exact decimals, rounded to whole currency
    units half up (0.5 goes up). Base salary is whole units of its own currency."""
    if base_salary < 0:
        raise ValueError("base salary cannot be negative")
    return int((Decimal(base_salary) * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def add_months(day: date, months: int) -> date:
    """The same day ``months`` later (or earlier); clamped to the month's last day."""
    total = day.year * 12 + day.month - 1 + months
    year, month = divmod(total, 12)
    month += 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def add_business_days(day: date, days: int) -> date:
    """``days`` working days (Monday to Friday) after ``day``. No public holidays."""
    current = day
    left = days
    while left > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            left -= 1
    return current


def invoice_due(offer_signed: date, terms: HireTerms) -> date:
    return offer_signed + timedelta(days=terms.invoice_due_days)


def refund_last_leaving_day(start: date, terms: HireTerms) -> date:
    """The last leaving date that still qualifies for a refund."""
    return add_months(start, terms.refund_window_months)


def report_is_late(offer_signed: date, reported_on: date, terms: HireTerms) -> bool:
    return reported_on > offer_signed + timedelta(days=terms.hire_report_days)


def introduction_carries_fee(introduced_on: date, offer_signed: date, terms: HireTerms) -> bool:
    """The 12-month rule: a hire whose offer is signed within the validity
    window of an introduction (inclusive) carries the fee."""
    return (
        introduced_on
        <= offer_signed
        <= add_months(introduced_on, terms.introduction_validity_months)
    )


def claim_deadline(introduced_on: date, terms: HireTerms) -> date:
    return add_business_days(introduced_on, terms.claim_window_business_days)


def earliest_prior_contact(introduced_on: date, terms: HireTerms) -> date:
    return add_months(introduced_on, -terms.prior_contact_months)


def refund_refusal(
    *, start: date, left_on: date, reason: str, reported_on: date, terms: HireTerms
) -> str | None:
    """None when the refund is due; otherwise the reason it is refused."""
    if reason not in REFUNDABLE_REASONS:
        return (
            f"Leaving for '{reason}' is not covered; only resigning or being let go "
            "for performance or conduct is."
        )
    if left_on < start:
        return "The leaving date is before the start date."
    last = refund_last_leaving_day(start, terms)
    if left_on > last:
        return (
            f"The hire left on {left_on}, after {last}, the end of the "
            f"{terms.refund_window_months}-month refund window."
        )
    if reported_on < left_on:
        return "The leaving date is in the future."
    if reported_on > left_on + timedelta(days=terms.refund_report_days):
        return (
            f"Reported on {reported_on}, more than {terms.refund_report_days} days "
            f"after the leaving date {left_on}."
        )
    return None
