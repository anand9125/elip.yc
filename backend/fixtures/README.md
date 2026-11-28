# Fixtures

Sample data every module can build and test against before the real
pipelines exist. `make seed` loads all of it into the session's database.

| Path | What | Shape |
|---|---|---|
| `jobs/jobs.json` | 300 real public job postings from 61 companies | list of `JobData` |
| `resumes/<slug>.pdf` or `.docx` | 12 resumes of invented people (6 PDF, 6 DOCX) | the file a person would upload |
| `resumes/<slug>.profile.json` | what each resume should parse into | `ProfileData` |
| `preferences/<slug>.json` | each person's dealbreakers and preferences | list of `PreferenceData` |
| `resumes/index.json` | one entry per person, tying the files together | see the file |

## Jobs

Snapshotted on 2026-11-28 from the public, unauthenticated job-board APIs of
Greenhouse, Lever and Ashby by `scripts/snapshot_jobs.py`. The title,
description, locations and URL are the posting as published. The structured
fields (`seniority`, `work_mode`, `country_codes`, `role_type`,
`employment_type`, `skills`, `summary`, and `salary_*` where the board did
not publish it as data) were filled by rules in that script, not by an LLM
and not by hand. They are right most of the time and wrong some of the time:
do not use them as ground truth for an eval. `work_mode` is null when
nothing in the posting says. `company.industry` and `company.size` were
entered by hand per company.

The spread: 12 functions (engineering 87, sales 36, marketing 27, operations
27, design 24, product 24, data 24, customer success 18, finance 12, people
9, legal 6, research 6), all 8 seniority levels, remote / hybrid / on-site /
unknown in roughly equal parts, and more than 30 countries.

To rebuild: `uv run python -m scripts.snapshot_jobs` (needs the network; the
result changes because boards change).

## Resumes and preferences

Twelve invented people. No real individual, employer or university: emails
are at `example.com` and phone numbers are fake. Each resume file contains
every fact in its `.profile.json` and nothing else, so a parser can be scored
against it. Five are early-career and seven are experienced; they cover
engineering (backend, frontend, mobile, ML, a manager), data, design,
product, sales, marketing, operations and customer success, in India (5),
the US (2), the UK, Germany, Singapore, Brazil and Nigeria.

Each preference set has at least one dealbreaker and two preferences, with
the `statement` written the way the person would say it.

The resume files are generated from the profile JSON:
`uv run python -m scripts.build_resume_files`. Edit the JSON, then rebuild.
