# Golden set: shortlist (v1, P3-S2)

One case is one (role, person) pair seen from the company side.

- **Roles:** six real postings from the index (Harvey backend Bengaluru, Mindtickle product
  designer Bengaluru/Pune onsite, Honeycomb enterprise AE remote US, Amplitude CS architect remote
  India, HelloFresh data analyst Berlin, Intercom ML scientist London) posted as hosted roles, and
  two roles written for the step (Juniper Health product designer remote India; Juniper Pay
  payments backend Bengaluru, fintech, salary stated).
- **People:** the twelve fixture people (`fixtures/resumes/*.profile.json`, contact details
  removed) with their fixture preferences; three have an employer block.
- **Labels (by hand):** `must_rule_out` when the person's own dealbreaker or the location rule (B25)
  excludes them; `status` only where the answer is clear; `private_terms` per person: their salary
  floor in the spellings a model uses, reasons for leaving they gave, blocked employers.
- **Rebuild:** `PYTHONPATH=. uv run python fixtures/golden/shortlist/build.py` against a database
  holding the real index.
