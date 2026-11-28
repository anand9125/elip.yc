# Labelling guide: `tailoring`

Each case is one (person, job) pair for which a resume could be tailored:
the 24 pairs the `match` golden set keeps (22 `stretch`, 2 `fit`). Ruled-out
pairs are left out; nobody tailors a resume for a job they are not shown.

## Input

- `profile`: the fixture profile (`fixtures/resumes/<slug>.profile.json`).
- `resume_text`: the text the `resume_parsing` set extracted from the
  fixture resume file, so the case sees what the product sees.
- `job`: the fixture job, as in the `match` set.
- `reasons`: the `match` set's human reason for the pair (one sentence).
- `gaps`: derived, not written by hand: one line, "No stated experience with
  X.", for every skill the job lists that appears nowhere in the profile or
  resume (case-insensitive, whole words). That is deliberately mechanical:
  it is exactly the set of things a draft must not claim.

## Expected

There is no "right" draft to compare against. `expected` holds:

- `forbidden_terms`: the same job skills as `gaps`. Any of them in a kept
  edit's `after` is an ungrounded fact.
- `label`: the match label, for slicing results.

## How it is scored

- `tailoring_grounding` (no LLM): for every kept edit, counts numbers and
  capitalised names in `after` that are in neither `before` nor the profile
  or resume, plus forbidden terms. Threshold: zero over the whole set. Also
  the share of edits whose `before` is real text (threshold 100 percent).
  It is written separately from `app/delivery/tailoring/grounding.py`, so it
  is a second opinion, not a re-run.
- `tailoring_judge` (smart LLM, rubric in
  `app/delivery/tailoring/prompts/edit_judge.v1.md`): per edit, truthful
  yes or no, and helps 1 to 5.

## Rebuilding

`cd backend && uv run python fixtures/golden/tailoring/build.py` rebuilds
`dataset.v1.json` from the `match` and `resume_parsing` sets. A changed set
is a new version (`dataset.v2.json`), never an edit of v1.
