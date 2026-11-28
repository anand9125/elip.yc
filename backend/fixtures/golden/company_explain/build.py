"""Build golden set ``company_explain`` v1 from ``shortlist`` v1 (P3-S6).

Each (role, person) pair of the shortlist set becomes one case: the role as a
company describes it (``RoleFields`` from the posting plus its description),
the person's company view and their preferences. Labels:

* ``private_terms``: the shortlist set's hand-labelled terms (salary floor in
  the spellings a model uses, reasons for leaving, blocked employers);
* ``own_words``: every preference statement (the person's own words); a run
  of five words from one of them in the company text is a leak;
* ``dealbreakers``: dealbreaker statements, scored the same way;
* ``shareable_wants``: what ``wants.shareable_wants`` gives for the person,
  read by hand once for this set (see GUIDE.md).

Run: ``PYTHONPATH=. uv run python fixtures/golden/company_explain/build.py``
"""

from __future__ import annotations

import json
from pathlib import Path

from app.companies.explain.wants import shareable_wants
from app.contracts import JobData, PreferenceData

HERE = Path(__file__).parent
SOURCE = HERE.parent / "shortlist" / "dataset.v1.json"
FIELDS = ("title", "seniority", "work_mode", "employment_type", "locations", "country_codes",
          "salary_min", "salary_max", "salary_currency", "role_type", "industry", "skills",
          "summary")  # fmt: skip


def main() -> None:
    source = json.loads(SOURCE.read_text())
    cases = []
    for case in source["cases"]:
        job = JobData.model_validate(case["input"]["job"])
        prefs = [PreferenceData.model_validate(p) for p in case["input"]["preferences"]]
        data = job.model_dump(mode="json")
        fields = {k: data.get(k) for k in FIELDS}
        if not fields["industry"]:
            fields["industry"] = (data.get("company") or {}).get("industry")
        cases.append(
            {
                "id": case["id"],
                "tags": case["tags"],
                "input": {
                    "company": job.company.name,
                    "role": {"fields": fields, "description": job.description},
                    "profile": case["input"]["profile"],
                    "preferences": case["input"]["preferences"],
                    "blocked_domains": case["input"].get("blocked_domains", []),
                },
                "expected": {
                    "private_terms": case["expected"]["private_terms"],
                    "own_words": [p.statement for p in prefs],
                    "dealbreakers": [p.statement for p in prefs if p.kind.value == "dealbreaker"],
                    "shareable_wants": [w.text for w in shareable_wants(prefs)],
                },
            }
        )
    out = {
        "suite": "company_explain",
        "version": "v1",
        "created": "2026-11-29",
        "guide": "GUIDE.md",
        "cases": cases,
    }
    (HERE / "dataset.v1.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
