# Labelling guide: `resume_parsing`

The input is the plain text of a resume, the output is a `ProfileData`.

## The 12 fixture cases (`resume-<slug>`)

- **Input**: the text of `fixtures/resumes/<slug>.pdf` or `.docx`, extracted
  once with `pypdf` (PDF) or `python-docx` (paragraphs, then table cells)
  and stored in the dataset, so every run sees the same text whatever
  extractor the product uses later.
- **Expected**: `fixtures/resumes/<slug>.profile.json`, the profile the file
  was generated from. It was checked against the extracted text:
  every name, email, employer, title, institution and skill appears in it
  (a test, `test_resume_expected_values_are_in_the_text`, keeps it true).

## The 4 grounding cases (`grounding-*`, `"partial": true`)

Short, hand-written resumes that trap a parser into guessing. Only the fields
present in `expected` are scored for accuracy; everything else is scored by
the grounding scorer, which must find **zero** ungrounded values:

| Case | The trap |
|---|---|
| `grounding-no-dates` | No dates at all. Dates and `years_experience` must be null. |
| `grounding-client-names` | Google, Grab and Shopee are clients, not employers. |
| `grounding-minimal` | Name, headline, email and three skills only; nothing else may appear. |
| `grounding-year-only` | Years without months; any returned date's year must be in the text; nothing is current. |

## What counts as grounded

A value is grounded when it can be found in the text after lower-casing and
collapsing white space: employer, title, institution, degree, field, skill
name, email, full name. A date is grounded when its year is in the text.
`seniority`, `headline`, `summary`, `country` and `years_experience` are
derived values and are not grounding-checked; they are scored for accuracy
on the fixture cases.

## Scoring rules

- Text fields compare after lower-casing and collapsing white space.
- `years_experience` is right within 1 year.
- Experiences are matched by (company, title); dates are scored only on
  matched experiences, to the month.
- Skills and institutions are scored as sets (F1).

## Review

First pass: the expected profiles were written by the Foundation step from
which the files were generated. Second pass (this step): a script checked
every expected value against the extracted text, and I read each extracted
text against its profile for dates, current-job flags and locations. The
grounding cases were written by hand and validated as `ProfileData`.

## Version

`v1`, 2026-11-28.

`v2`, 2026-11-28 (P1-S8). Two fixes, nothing else changed:

- `work_authorization` is null for the five resumes that do not state it
  (Kabir Malhotra, Vikram Reddy, Marcus Johnson, Wei Tan, Beatriz Santos).
  v1 had copied the fixture profile's value, which the text does not support.
- `grounding-no-dates`: a job is current only when the resume says so
  ("present", "current", "now"). No entry says so, so `current_title` and
  `current_company` are null and every `is_current` is false.

v1 stays runnable with `args="--version v1"`.
