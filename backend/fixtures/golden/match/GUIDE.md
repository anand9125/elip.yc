# Labelling guide: `match` (v2)

v2 replaces v1 as the suite's default (`match.toml`, `version = "v2"`).
v1 (`dataset.v1.json`, 60 pairs on the 300 fixture jobs) stays runnable with
`args="--version v1"`, under the v1 rules below the line.

Each v2 case is one fixture person (`fixtures/resumes/<slug>.profile.json`),
their rules (`fixtures/preferences/<slug>.json`) and one **real job from the
index**, drawn from what the funnel actually retrieves for that person, plus
hard cases looked for on purpose. The job's fields are stored in the case
(a snapshot), so the set does not change when the index does.

The label says what a careful recruiter working for this person would tell
them about this job.

## Labels

Decide in this order and stop at the first that applies.

1. **`ruled_out`, dealbreaker** (`dealbreaker_broken: true`): the job clearly
   breaks one of the person's dealbreakers, and the job states the value that
   breaks it. **An unknown value never breaks a dealbreaker** (no salary does
   not break "at least 170k"; no work mode does not break "not on site").
   A salary in another currency breaks only when it is more than 15 percent
   clear of the line.

2. **`ruled_out`, cannot work from there** (decision B25,
   `dealbreaker_broken: false`). Where a person can work from is a hard
   requirement even when they did not write it down. The person can work
   from their own city (and its usual metro names: Bengaluru = Bangalore,
   Gurugram = Gurgaon, Delhi NCR), from any city their location rules name,
   and from anywhere in a country their location rules name without cities.
   Nobody in the fixtures has said they would relocate.

   | the job | the person's own city | another city, same country | another country |
   |---|---|---|---|
   | on site or hybrid | keep | **ruled out** | **ruled out** |
   | work mode not stated, a place named | keep, `to_check` the work mode | **ruled out**, unless the posting says it can be done remotely or from the person's city | **ruled out** |
   | remote, names the person's country (or "anywhere") | keep | keep | keep |
   | remote, says nothing about where it hires | keep, `to_check` where it hires | keep, `to_check` | keep, `to_check` |
   | remote, hires only in other countries or regions that exclude theirs | **ruled out** | — | **ruled out** |

   A job listed in several places is judged on the best one for the person
   ("Bengaluru, Pune, Remote India" is fine for someone in Bengaluru). A
   posting whose locations name only the country ("India") with no work mode
   is kept with "which city" in `to_check`.

3. **`ruled_out`, no fit** (`dealbreaker_broken: false`): a different
   profession with nothing in the profile that supports the move (a backend
   engineer for a recruiter job); a level two or more steps off; or a hard
   requirement the person plainly cannot meet (a licence, a security
   clearance, a language the profile does not show and the posting requires).

4. **`strong_fit`**: same function, level within one step, the core skills
   the job asks for appear in the profile, the person can work from there,
   and no preference with weight 0.7 or more is clearly unmet. **Unknowns
   are not gaps**: salary not stated does not stop a pair being `strong_fit`.
   You would put it at the top of their list. (P1-S7: GitLab Senior Backend
   Engineer, remote India, for a senior Go/Python backend engineer in
   Bengaluru is `strong_fit`, not `stretch`.)

5. **`fit`**: a good match with one or two real gaps: a secondary skill to
   learn, a strong preference clearly unmet (on site for someone who prefers
   hybrid, a consumer product for a B2B person), a level one step off in the
   less comfortable direction, a domain new to them.

6. **`stretch`**: worth showing but a real reach: a core skill missing, the
   level a full step up with gaps, a neighbouring function the profile only
   partly supports.

Preferences (not dealbreakers) never rule a job out; they move it between
`strong_fit`, `fit` and `stretch`.

## Fields

- `label`, `status` (`kept` unless `ruled_out`).
- `dealbreaker_broken` and `dealbreaker` (the rule's `statement`), for case 1.
- `location_rule`: true for case 2 (B25). Reported separately so a location
  error can be told apart from a judgement error.
- `reason`: one or two sentences citing the profile and the job.
- `difficulty`: `clear` or `borderline`. Borderline means the two blind
  labellers disagreed and the resolution was a judgement call, or either
  neighbouring label is defensible.
- `to_check`: unknowns the judge should raise.
- `tags`: the person's slug, how the job was picked (`new-top`, `old-top`,
  `loc-unknown-own-city`, `loc-unknown-other-city`,
  `loc-unknown-other-country`, `loc-onsite-hybrid-elsewhere`,
  `loc-remote-elsewhere`, `loc-remote-unstated`, `dealbreaker`, `p1s7-*`),
  and `positive` for `strong_fit` and `fit`.

## How v2 was labelled

1. Two labellers each labelled every pair blind, from this guide, the
   profile, the rules and the posting (cut at 3,500 characters), without
   seeing the other's labels or any model output.
2. The step owner resolved every disagreement against this guide, writing
   the reason, and marked those cases `borderline`.
3. Agreement before resolution is reported in `match.toml` and the P1-S8
   report.

---

B25 replaced v1's location rule (v1 labelled an on-site job in another city
`stretch`). v1 is kept so old runs stay comparable.

## v1 guide, unchanged (for `dataset.v1.json`)

Each case is one fixture person (`fixtures/resumes/<slug>.profile.json`),
their preference set (`fixtures/preferences/<slug>.json`) and one fixture job
(`fixtures/jobs/jobs.json`, by index). The label says what a careful human
recruiter would tell this person about this job. Five pairs per person, 60 in
all, chosen to cover clear fits, borderline cases and dealbreaker cases.

### Labels

Decide in this order and stop at the first that applies.

1. **`ruled_out`, dealbreaker** (`dealbreaker_broken: true`): the job clearly
   breaks one of the person's **dealbreakers**, and the job states the value
   that breaks it. Examples: an onsite job for someone whose dealbreaker is
   "not onsite"; a job in Amsterdam for someone who will only work in
   Gurugram, Delhi or Noida; a fintech company for someone who said no
   fintech; a senior role for someone whose dealbreaker is entry level or
   below. **An unknown value never breaks a dealbreaker** (no salary in the
   posting does not break "at least 170k"; no work mode does not break "not
   onsite"). Those pairs are labelled on the rest of the evidence and the
   unknown goes in `to_check`. A salary in another currency is compared only
   when the conversion is not close (more than 15 percent clear of the line);
   otherwise it is unknown.
2. **`ruled_out`, no fit** (`dealbreaker_broken: false`): no dealbreaker is
   broken, but the person could not credibly be put forward: a different
   function with nothing in the profile that supports it (a backend engineer
   for a recruiter job), or a hard requirement in the job the person plainly
   cannot meet (must already hold a licence they lack; "must be based in
   Canada" for someone with no right to work there and no remote option).
3. **`strong_fit`**: function, level and core skills line up, nothing
   important is missing, and the job meets the person's main preferences.
   You would put this at the top of their list.
4. **`fit`**: a good match with one or two gaps or unmet preferences (a
   skill to learn, a preferred work mode missing, salary unknown, a level
   one step off).
5. **`stretch`**: worth showing but a real reach: the level is two steps
   off, a core skill is missing, the domain is new, or the location means a
   move the person has not ruled out.

Preferences (not dealbreakers) never rule a job out; they move it between
`strong_fit`, `fit` and `stretch`.

### Fields

- `label`: one of the four above. The eval scores `status` (`kept` unless
  `ruled_out`) and `label` separately.
- `dealbreaker_broken`: true only for case 1. The hard-failure scorer counts
  a kept verdict on such a case as a failure; its threshold is zero.
- `dealbreaker`: the `statement` of the broken dealbreaker, for case 1.
- `reason`: one or two sentences a recruiter would say, citing the profile
  and the job.
- `difficulty`: `clear` or `borderline`. Borderline means a second careful
  reader could reasonably pick the neighbouring label; the label agreement
  metric also reports "within one step" so these do not dominate.
- `to_check`: unknowns the judge should raise (salary not stated, work mode
  not stated).

### Review

First pass: labelled by a reader who saw the profile, the preferences and
the whole posting. Second pass: a second reader re-labelled every pair
without seeing the first label; disagreements were listed. Third pass: the
step owner resolved each disagreement against this guide and marked
genuinely two-way cases `borderline`.

### Version

`v1`, 2026-11-28.

## v4 (L2)

v3 plus 6 cases built by `tests/matching/golden_l2.py` under B47: a real job
that is on site or hybrid and names only a country, for a fixture person with
a home city in that country who has not said they would relocate. Each is
`ruled_out` with `location_rule` true. The first is the BitGo "Product
Designer – India" case from the P2-S9 walk, with the rules Priya gave there.
Oliver's candidate (Elastic, "United Kingdom") was left out: his rules accept
anywhere in the UK, so B47 does not apply.
