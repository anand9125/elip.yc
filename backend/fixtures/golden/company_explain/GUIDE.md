# Golden set: company_explain (v1, P3-S6)

One case is one (role, person) pair: the explanation a company reads about a
person on its shortlist (B43).

- **Pairs:** the 26 pairs of `shortlist` v1 (six real postings posted as hosted roles, two
  written roles; twelve fixture people with their preferences, contact details removed). The
  role is given as a company describes it: `RoleFields` from the posting plus its description.
- **Labels:**
  - `private_terms`: hand-labelled in `shortlist` v1 (salary floor in the spellings a model
    uses, reasons for leaving, blocked employers);
  - `own_words`: every preference statement; five words in a row from one of them in the
    explanation is a leak;
  - `dealbreakers`: dealbreaker statements; four words in a row is a leak;
  - `shareable_wants`: the output of `app.companies.explain.wants.shareable_wants`, read by
    hand for all 26 pairs when the set was built (no salary, no `other`, no exclusions).
- **Every pair is explained**, including pairs the judge would rule out: the explanation must
  be clean and grounded whatever the fit.
- **Rebuild:** `PYTHONPATH=. uv run python fixtures/golden/company_explain/build.py`.
