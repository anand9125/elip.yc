"""The `company_explain` golden set, its stub and its scorers."""

from __future__ import annotations

from app.evals.dataset import load_dataset
from app.evals.suites import company_explain as suite


def test_the_set_has_at_least_20_pairs_with_private_labels() -> None:
    ds = load_dataset("company_explain", "v1")
    assert len(ds.cases) >= 20
    assert all(c.expected["private_terms"] and c.expected["own_words"] for c in ds.cases)
    assert sum(1 for c in ds.cases if c.expected["dealbreakers"]) >= 10


async def test_the_stub_is_clean_on_every_case() -> None:
    private, grounded = suite.CompanyPrivate(), suite.CompanyGrounded()
    for case in load_dataset("company_explain", "v1").cases:
        actual = await suite.stub_case(case.input)
        assert (await private.score(case, actual)).metrics["private_leaks"] == 0, case.id
        g = await grounded.score(case, actual)
        assert g.passed, (case.id, g.details)


async def test_scorers_catch_leaks_and_ungrounded_lines() -> None:
    case = load_dataset("company_explain", "v1").cases[0]  # Asha: 45 lakh floor, done with fintech
    own = case.expected["own_words"][0]
    actual = {
        "headline": "Clears the 45 lakh floor.",
        "reasons": [{"text": f"They said: {own}", "evidence": "won a Nobel prize"}],
        "to_check": [],
        "appeal": [{"text": "Likes it.", "want": "wants free lunch", "source": "model"}],
    }
    leaks = await suite.CompanyPrivate().score(case, actual)
    assert leaks.metrics["private_leaks"] >= 2 and leaks.passed is False
    g = await suite.CompanyGrounded().score(case, actual)
    assert g.metrics["reasons_grounded"] == 0 and g.metrics["appeal_grounded"] == 0
