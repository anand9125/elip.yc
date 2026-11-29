"""The golden sets: shape, size, and that their labels can be trusted."""

from __future__ import annotations

import json
import re
from collections import Counter

import pytest

from app.contracts import JobData, JudgeVerdict, PreferenceData, ProfileData
from app.evals.dataset import GOLDEN_ROOT, DatasetError, load_dataset
from app.evals.suite import list_suites, load_suite, resolve
from app.evals.suites import job_enrichment as je_adapter


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).lower()


def test_every_suite_loads_and_points_at_a_dataset_and_guide() -> None:
    # match and resume_parsing run v2 (P1-S8); --dataset-version v1 runs the old sets.
    assert {"job_enrichment", "match", "resume_parsing"} <= set(list_suites())
    assert not [n for n in list_suites() if "." in n]
    for name in list_suites():
        suite = load_suite(name)
        dataset = load_dataset(suite.dataset, suite.dataset_version)
        assert dataset.suite == name
        assert (dataset.path.parent / "GUIDE.md").is_file()
        resolve(suite.stub_target)
        __import__(suite.adapter)
        assert suite.thresholds, f"{name} has no thresholds"
        assert all(t.why for t in suite.thresholds), f"{name}: every threshold needs a reason"


def test_job_enrichment_set() -> None:
    ds = load_dataset("job_enrichment", "v1")
    assert len(ds.cases) == 50
    fixtures = json.loads((GOLDEN_ROOT.parent / "jobs" / "jobs.json").read_text())
    for case in ds.cases:
        index = int(case.id.split("-")[1])
        assert case.input["description"] == fixtures[index]["description"]
        JobData.model_validate(case.input)  # the target's input is a valid JobData
        exp = {**case.input, **case.expected}
        JobData.model_validate(exp)  # the labels use only valid values
        assert set(case.expected) == set(je_adapter.FIELDS)
        assert case.expected["country_codes"] == sorted(set(case.expected["country_codes"]))
        if case.expected["salary_min"] is not None:
            assert case.expected["salary_currency"] is not None
    # Unknown stays unknown: the set must exercise it.
    assert sum(c.expected["work_mode"] is None for c in ds.cases) >= 10
    assert len({c.expected["role_type"] for c in ds.cases}) >= 10


def test_resume_expected_values_are_in_the_text() -> None:
    ds = load_dataset("resume_parsing", "v1")
    assert Counter(t for c in ds.cases for t in c.tags) == {"fixture": 12, "grounding": 4}
    for case in ds.cases:
        profile = ProfileData.model_validate(case.expected)
        text = norm(case.input["text"])
        values = [profile.contact.full_name, profile.contact.email, profile.current_company]
        values += [e.company for e in profile.experiences] + [e.title for e in profile.experiences]
        values += [e.institution for e in profile.education] + [s.name for s in profile.skills]
        for value in values:
            if value:
                assert norm(value) in text, f"{case.id}: {value!r} is not in the resume text"
        for exp in profile.experiences:
            for d in (exp.start_date, exp.end_date):
                if d:
                    assert str(d.year) in text, f"{case.id}: year {d.year} not in text"


def test_match_set() -> None:
    ds = load_dataset("match", "v1")
    assert len(ds.cases) == 60
    labels = Counter(c.expected["label"] for c in ds.cases)
    assert set(labels) <= {"strong_fit", "fit", "stretch", "ruled_out"}
    assert sum(c.expected["dealbreaker_broken"] for c in ds.cases) >= 15
    assert Counter(c.expected["difficulty"] for c in ds.cases).keys() == {"clear", "borderline"}
    people = Counter(c.tags[0] for c in ds.cases)
    assert len(people) == 12 and set(people.values()) == {5}
    for case in ds.cases:
        ProfileData.model_validate(case.input["profile"])
        prefs = [PreferenceData.model_validate(p) for p in case.input["preferences"]]
        JobData.model_validate(case.input["job"])
        e = case.expected
        assert (e["status"] == "ruled_out") == (e["label"] == "ruled_out")
        assert e["reason"]
        if e["dealbreaker_broken"]:
            assert e["status"] == "ruled_out"
            assert e["dealbreaker"] in {p.statement for p in prefs if p.kind == "dealbreaker"}
        # an expected verdict is a valid JudgeVerdict
        JudgeVerdict(
            status=e["status"],
            label=None if e["label"] == "ruled_out" else e["label"],
            headline_reason=e["reason"],
            ruled_out_reason=e["reason"] if e["status"] == "ruled_out" else None,
        )


def test_missing_version_fails_clearly() -> None:
    with pytest.raises(
        DatasetError,
        match=r"available: \['dataset.v1.json', 'dataset.v2.json', 'dataset.v3.json', 'dataset.v4.json'\]",
    ):
        load_dataset("match", "v9")


def test_select_subset() -> None:
    ds = load_dataset("match", "v1")
    assert len(ds.select(limit=3)) == 3
    assert all("dealbreaker" in c.tags for c in ds.select(tags=["dealbreaker"]))
    one = ds.cases[0].id
    assert [c.id for c in ds.select(ids=[one])] == [one]
    with pytest.raises(DatasetError):
        ds.select(ids=["nope"])


def test_older_dataset_versions_still_load() -> None:
    """``make eval suite=match version=v1`` runs these (the .v1 suites are gone)."""
    for name in ("match", "resume_parsing"):
        assert load_dataset(name, "v1").cases
