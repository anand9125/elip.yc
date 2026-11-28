# Labelling guide: `job_enrichment`

Each case is one real posting from `fixtures/jobs/jobs.json` (every sixth
posting, indices 0, 6, ..., 294). The input is what a board gives us: company
name, title, the posted locations and the plain-text description. The
expected output is the structured fields of `JobData` that enrichment must
fill. **Label from the posting text only.** The rule-filled values in the
fixture are not ground truth and were ignored.

The rule for every field: **unknown stays unknown.** If the posting does not
say it, the label is `null` (or `[]`), and a target that guesses is wrong.

| Field | How to label |
|---|---|
| `seniority` | The level of the role, on the ladder `intern, entry, mid, senior, staff, manager, director, executive`. Use the title first, then the stated years. "Intern"/"internship" → `intern`. "New grad", "junior", "associate", 0–2 years → `entry`. No level word and 2–5 years, or "II" → `mid`. "Senior", "Sr." or 5+ years as an individual contributor → `senior`. "Staff", "Principal", "Lead" as an individual contributor, "Architect" → `staff`. Manages people ("Manager", "Team Lead" with reports, "Head of" a team) → `manager`. "Director", "Head of" a function or region with managers under them → `director`. VP, C-level, "Chief", "Field CTO" → `executive`. A role whose title is a function and not a level ("Account Executive", "Product Marketing Manager" as an IC) is labelled by its years and scope, not by the word "Manager" or "Executive". `null` only when nothing gives a level. |
| `work_mode` | `remote`, `hybrid` or `onsite`, **only when the posting says so** ("remote", "home based", "hybrid", "x days in the office", "office based", "on-site"). A city alone is not `onsite`. Remote within a country is still `remote`. |
| `employment_type` | `full_time`, `part_time`, `contract`, `internship` or `temporary`, only when stated or unmistakable. An internship title → `internship`. A fixed-term contract → `contract`. "Permanent"/"full-time" → `full_time`. Otherwise `null`. |
| `role_type` | The job function, one of `engineering, data, design, product, sales, marketing, operations, customer_success, finance, people, legal, research, other`. What the person does all day, not the team name. Solutions/sales engineers and solutions architects who support selling → `sales`. Support engineers → `customer_success`. Data scientists, analysts and analytics engineers → `data`. ML engineers who ship production systems → `engineering`; research scientists → `research`. Program and project managers → `operations` unless they own a product (`product`). Recruiters, HR, workplace → `people`. Compliance, risk, AML → `operations`; counsel and regulatory lawyers → `legal`; accounting, payroll, tax, audit, FP&A → `finance`. Executive assistants → `operations`. |
| `country_codes` | ISO 3166-1 alpha-2 for every country the job can be done from, from the posted locations and the text. "Remote, United States" → `["US"]`. "EMEA"/"APAC"/"Europe" with no country named → `[]` (a region is not a country). Sorted, no duplicates. |
| `salary_min`, `salary_max`, `salary_currency` | Yearly base salary only, as whole units, **only when the description states a number**. A single figure fills both. Monthly or hourly figures are converted only when the period is stated (monthly × 12). OTE and equity are not base: when only OTE is given, record the stated base split if there is one, otherwise `null`. Ranges in "k" are expanded (`$120k` → `120000`). `null` when no number is in the text, even if the fixture has one. |
| `skills` | Up to 8 concrete, named skills or tools the posting asks for (languages, frameworks, products, methods with a name: "Python", "Kubernetes", "Salesforce", "SQL", "Figma", "MEDDICC", "financial modelling"). No soft skills ("communication", "ownership"), no degrees, no years. Written in their common short form. The scorer compares sets after lower-casing, so order does not matter, and it is scored by recall against this list: a target may list more. |

## Review

First pass: each posting was labelled by a reader working only from the text
above. Second pass: a different reader checked every field against the
posting and flagged disagreements. Third pass: the step owner resolved every
flagged field (7 of 500: 4 changed, 3 kept, listed in the P1-S4 report). Fields still ambiguous after that
are `null` (with a note in `notes`) rather than a guess, because the eval
must not punish a target for refusing to guess.

## Version

`v1`, 2026-11-28. A changed label is a new file `dataset.v2.json`; old runs
keep pointing at the version they used.
