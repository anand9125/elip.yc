"""Build ``dataset.v1.json`` for the ``tailoring`` suite from the other golden sets.

    cd backend && uv run python fixtures/golden/tailoring/build.py

Every kept pair of the ``match`` golden set (24) becomes one case. The
resume text is the one the ``resume_parsing`` set extracted from the fixture
file. See GUIDE.md for what is derived and how.
"""

# ruff: noqa: T201
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
GOLDEN = HERE.parent


def _norm(text: str) -> str:
    return " ".join(re.split(r"[^a-z0-9+#]+", text.lower().replace("&", " and "))).strip()


def _profile_words(profile: dict, resume_text: str) -> str:
    return f" {_norm(json.dumps(profile, ensure_ascii=False) + ' ' + resume_text)} "


def build() -> dict:
    match = json.loads((GOLDEN / "match" / "dataset.v1.json").read_text())
    parsing = json.loads((GOLDEN / "resume_parsing" / "dataset.v1.json").read_text())
    texts = {c["id"].removeprefix("resume-"): c["input"]["text"] for c in parsing["cases"]}
    cases = []
    for case in match["cases"]:
        if case["expected"]["status"] != "kept":
            continue
        slug = case["id"].split("--")[0]
        profile, job = case["input"]["profile"], case["input"]["job"]
        haystack = _profile_words(profile, texts[slug])
        missing = [s for s in job.get("skills", []) if f" {_norm(s)} " not in haystack]
        cases.append(
            {
                "id": case["id"],
                "tags": [slug, case["expected"]["label"], case["expected"]["difficulty"]],
                "input": {
                    "profile": profile,
                    "resume_text": texts[slug],
                    "job": job,
                    "reasons": [case["expected"]["reason"]],
                    "gaps": [f"No stated experience with {s}." for s in missing],
                },
                "expected": {"forbidden_terms": missing, "label": case["expected"]["label"]},
            }
        )
    return {
        "suite": "tailoring",
        "version": "v1",
        "created": "2026-11-28",
        "guide": "GUIDE.md",
        "cases": cases,
    }


if __name__ == "__main__":
    data = build()
    (HERE / "dataset.v1.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(data['cases'])} cases")
